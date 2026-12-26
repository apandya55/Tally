from __future__ import annotations

import base64
import importlib.util
import io
import json
import logging
import os
import re
import secrets
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from PIL import Image
from pydantic import BaseModel, Field
from starlette.formparsers import MultiPartParser

from backend import forms as form_files
from backend import pages, reading, saving, storage
from backend.exporting import build_table, to_csv, to_xlsx
from backend.extraction import HANDWRITING, TESSERACT, VISION, engines_ready, extract_fields
from backend.imaging import (
    HEIC_SUFFIXES,
    MAX_BATCH_BYTES,
    MAX_BATCH_PAGES,
    expand_upload,
    image_quality,
    image_quality_bytes,
    reads_heic,
)
from backend.security import LocalRequestGuard, UploadBodyLimit, configured_access_token
from backend.storage import (
    KEY_CHECK_NAME,
    VOLATILE,
    VOLATILE_HISTORY,
    VOLATILE_IMAGE_TYPES,
    VOLATILE_IMAGES,
    VOLATILE_LOCKS,
    KeyRecoveryError,
    count_progress,
    count_volatile_progress,
    db,
    delete_scans_if_reviewed,
    has_encrypted_rows,
    now,
    open_cipher,
    record_workspace_key_check,
    remove_batch_files,
    volatile_form,
    volatile_lock,
    workspace_cipher_error,
)
from backend.views import batch_detail, batch_list, engine_note, form_detail, progress
from eval import layouts
from eval.alignment import align_to_template
from eval.handwriting import load_confidence
from eval.identify import identify
from eval.pipeline import normalize_value
from tools.synth.templates import TEMPLATES

# The demo, benchmark and calibration tools read pages through this module.
__all__ = ["align_to_template", "app", "extract_fields", "normalize_value"]

ROOT = Path(__file__).resolve().parents[1]
APP_VERSION = "0.6.0"
SAMPLE_DIR = ROOT / "samples"
SAMPLE_MANIFEST = SAMPLE_DIR / "manifest.json"
FRONTEND = ROOT / "frontend" / "out"
logger = logging.getLogger("tally")
# Uploads max out at 15 MB each. Keep multipart stuff in memory so no-retention
# requests dont dump the original image into some temp folder.
MultiPartParser.spool_max_size = MAX_BATCH_BYTES + 1024 * 1024
class LayoutChoice(BaseModel):
    template_id: str = Field(max_length=80)


class LockRequest(BaseModel):
    reviewer: str = Field(default="local-user", pattern=r"^(local-user|reviewer-[A-Za-z0-9_-]{1,40})$")


class CursorRequest(BaseModel):
    field_id: str | None = Field(default=None, max_length=200)


def load_sample_batches():
    """Read the sample manifest and validate each listed page."""
    try:
        manifest = json.loads(SAMPLE_MANIFEST.read_text())
        batches = manifest["batches"]
        if not isinstance(batches, list) or not batches:
            raise ValueError("manifest must contain at least one sample batch")
        batch_ids = set()
        for batch in batches:
            if not isinstance(batch, dict):
                raise ValueError("sample batch must be an object")
            for key in ("id", "title", "story", "template", "form_count", "image_files"):
                if key not in batch:
                    raise ValueError(f"sample batch is missing {key}")
            if not isinstance(batch["id"], str) or not batch["id"] or batch["id"] in batch_ids:
                raise ValueError("sample batch IDs must be non-empty and unique")
            batch_ids.add(batch["id"])
            if not all(isinstance(batch[key], str) and batch[key] for key in ("title", "story")):
                raise ValueError(f"sample batch {batch['id']} has invalid descriptive fields")
            if batch["template"] not in TEMPLATES:
                raise ValueError(f"sample batch {batch['id']} references an unknown template")
            if not isinstance(batch["image_files"], list) or not batch["image_files"]:
                raise ValueError(f"sample batch {batch['id']} has no image files")
            if batch["form_count"] != len(batch["image_files"]):
                raise ValueError(f"sample batch {batch['id']} form_count does not match image_files")
            for filename in batch["image_files"]:
                if not isinstance(filename, str) or not filename:
                    raise ValueError(f"sample batch {batch['id']} has an invalid image filename")
                candidate = (SAMPLE_DIR / filename).resolve()
                if candidate.parent != SAMPLE_DIR.resolve() or candidate.suffix.lower() != ".png" or not candidate.is_file():
                    raise ValueError(f"invalid or missing sample image: {filename}")
        return sorted(batches, key=lambda batch: batch["id"])
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Synthetic sample manifest is invalid: {exc}") from exc


SAMPLE_BATCHES = load_sample_batches()


@asynccontextmanager
async def lifespan(app: FastAPI):
    interrupted = reading.queue_interrupted_forms()
    threading.Thread(target=_read_batches, args=(interrupted,), name="tally-resume", daemon=True).start()
    threading.Thread(target=VISION.warm_up, name="tally-warm-up", daemon=True).start()
    yield


app = FastAPI(title="Tally", version=APP_VERSION, lifespan=lifespan)
app.add_middleware(UploadBodyLimit)
app.add_middleware(LocalRequestGuard)


@app.exception_handler(KeyRecoveryError)
async def key_recovery_error(request, exc: KeyRecoveryError):
    return JSONResponse({"detail": str(exc)}, status_code=503)


def template_json(template_id: str):
    template = layouts.find(template_id)
    if template is None:
        raise HTTPException(400, "Unknown form template")
    is_custom = isinstance(template, layouts.CustomLayout)
    return {
        "id": template_id,
        "title": template.title,
        "custom": is_custom,
        "quick_check": template.quick_check if is_custom else True,
        "image_size": template.image_size,
        "fields": [
            {"id": f.field_id, "label": f.label, "type": f.field_type, "bbox": f.bbox_frac} for f in template.fields
        ],
    }


def _missing_dependencies() -> list[str]:
    checks = (
        ("cv2", "OpenCV (page alignment)"),
        ("fitz", "PyMuPDF (PDF support)"),
        ("openpyxl", "openpyxl (Excel export)"),
        ("cryptography", "cryptography (encrypted storage)"),
    )
    return [label for module, label in checks if importlib.util.find_spec(module) is None]


@app.get("/api/health")
def health():
    storage_paths = (storage.DATA_DIR, storage.UPLOAD_DIR, storage.TEMP_DIR)
    storage_ready = all(path.exists() and os.access(path, os.W_OK) for path in storage_paths)
    cipher_ready = open_cipher() is not None
    missing = _missing_dependencies()
    return {
        "ok": True,
        "ready": storage_ready,
        "version": APP_VERSION,
        "mode": "single-computer local workspace",
        "local_only": True,
        "network_calls": 0,
        "handwriting_model": HANDWRITING is not None,
        "confidence_model": bool(load_confidence()),
        "tesseract": TESSERACT.available,
        "apple_vision": VISION.available,
        "ocr_available": engines_ready(),
        "missing_dependencies": missing,
        "retained_values_encrypted": cipher_ready,
        "access_token_required": bool(configured_access_token()),
        "storage_writable": storage_ready,
        "engine_note": engine_note(),
        "reads_heic": reads_heic(),
    }


@app.get("/api/samples")
def samples():
    """Return sample batches and page URLs from the manifest."""
    return {
        "batches": [
            {
                "id": batch["id"],
                "title": batch["title"],
                "story": batch["story"],
                "template_id": batch["template"],
                "total_forms": len(batch["image_files"]),
                "first_image": batch["image_files"][0],
                "download_url": f"/api/samples/{batch['image_files'][0]}",
                "pages": [{"name": name, "download_url": f"/api/samples/{name}"} for name in batch["image_files"]],
            }
            for batch in SAMPLE_BATCHES
        ]
    }


@app.get("/api/samples/{sample_name}")
def sample(sample_name: str):
    """Serve one checked-in fabricated sample for onboarding."""
    if sample_name not in {name for batch in SAMPLE_BATCHES for name in batch["image_files"]}:
        raise HTTPException(404, "Sample not found")
    candidate = (SAMPLE_DIR / sample_name).resolve()
    if candidate.parent != SAMPLE_DIR.resolve():
        raise HTTPException(404, "Sample not found")
    if not candidate.exists():
        raise HTTPException(404, "Sample not found")
    return FileResponse(candidate, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.get("/api/templates")
def templates():
    return [template_json(tid) for tid in [*TEMPLATES, *(layout.template_id for layout in layouts.custom())]]


def _custom_layout(template_id: str) -> layouts.CustomLayout:
    layout = layouts.find(template_id)
    if layout is None:
        raise HTTPException(404, "Layout not found")
    if not isinstance(layout, layouts.CustomLayout):
        raise HTTPException(409, "Built-in layouts cannot be changed. Add your own instead.")
    return layout


def _batches_using(template_id: str, *, processing_only: bool = False) -> int:
    with db() as conn:
        rows = conn.execute("SELECT status FROM batches WHERE template_id = ?", (template_id,)).fetchall()
    with volatile_lock:
        statuses = [row["status"] for row in rows] + [
            b["status"] for b in VOLATILE.values() if b["template_id"] == template_id
        ]
    return sum(1 for status in statuses if status == "processing" or not processing_only)


@app.post("/api/templates/draft")
async def draft_template(file: UploadFile = File(...), page: int = Form(1)):
    """Read a blank form and suggest its fields. Nothing is saved."""
    raw = await file.read()
    draft = await run_in_threadpool(form_files.read_blank, file.filename or "", raw, page)
    blank = draft.pop("image")
    buffer = io.BytesIO()
    blank.save(buffer, format="PNG")
    return {
        **draft,
        "image": "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode(),
        "image_size": blank.size,
        "warnings": await run_in_threadpool(form_files.warnings_for, blank),
    }


@app.post("/api/templates", status_code=201)
async def create_template(file: UploadFile = File(...), layout: str = Form(...), page: int = Form(1)):
    raw = await file.read()
    blank = (await run_in_threadpool(form_files.read_blank, file.filename or "", raw, page, detect=False))["image"]
    try:
        created = await run_in_threadpool(layouts.create, json.loads(layout), blank)
    except (ValueError, RecursionError) as exc:
        detail = str(exc) if isinstance(exc, layouts.LayoutError) else "The layout must be JSON."
        raise HTTPException(400, detail) from exc
    except OSError as exc:
        raise HTTPException(503, "The layout could not be saved. Check the data folder permissions.") from exc
    return template_json(created.template_id)


@app.put("/api/templates/{template_id}")
def update_template(template_id: str, layout: dict[str, Any]):
    _custom_layout(template_id)
    if _batches_using(template_id, processing_only=True):
        raise HTTPException(409, "A batch that uses this layout is still being read. Save again when it finishes.")
    try:
        layouts.update(template_id, layout)
    except layouts.LayoutError as exc:
        raise HTTPException(400, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503, "The layout could not be saved. Check the data folder permissions.") from exc
    return template_json(template_id)


@app.get("/api/templates/{template_id}/blank")
def template_blank(template_id: str):
    return Response(layouts.blank_bytes(_custom_layout(template_id)), media_type="image/png")


@app.get("/api/templates/{template_id}/file")
def template_file(template_id: str):
    """The whole form in one file, for another computer running Tally."""
    layout = _custom_layout(template_id)
    name = layouts.slug(layout.title, "-", "form")
    return Response(
        form_files.shared_file(layout),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{name}.tally.json"'},
    )


@app.delete("/api/templates/{template_id}")
def delete_template(template_id: str):
    _custom_layout(template_id)
    if _batches_using(template_id):
        raise HTTPException(409, "Delete the batches that use this layout first. Their review still needs it.")
    layouts.remove(template_id)
    return {"ok": True, "deleted": template_id}


AUTO = "auto"  # work out which form each page is


@app.post("/api/batches")
async def create_batch(
    background_tasks: BackgroundTasks,
    template_id: str = Form("pantry_intake"),
    batch_name: str = Form(""),
    retention: str = Form("delete_after_review"),
    files: list[UploadFile] = File(...),
):
    if retention not in {"no_retention", "delete_after_review", "keep_until_deleted"}:
        raise HTTPException(400, "Unknown retention setting")
    if retention == "keep_until_deleted" and os.environ.get("TALLY_ALLOW_KEEP_UNTIL_DELETED") != "1":
        raise HTTPException(400, "Keep-until-deleted retention is disabled; set TALLY_ALLOW_KEEP_UNTIL_DELETED=1 to enable it")
    if not files:
        raise HTTPException(400, "Choose at least one image")
    if template_id != AUTO:
        template_json(template_id)
    batch_name = " ".join(batch_name.split())[:120]
    if retention != "no_retention":
        cipher = open_cipher(create=False)
        if cipher is not None:
            cipher_error = workspace_cipher_error(cipher, backfill=False)
            if cipher_error:
                raise HTTPException(503, cipher_error)
        elif has_encrypted_rows():
            raise HTTPException(
                503,
                "Encrypted storage is unavailable. Choose memory-only mode or repair the local encryption key before uploading.",
            )
    uploads = []
    received_bytes = 0
    expanded_bytes = 0
    for upload in files:
        suffix = Path(upload.filename or "form.jpg").suffix.lower()
        if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".pdf", *HEIC_SUFFIXES}:
            raise HTTPException(400, f"Unsupported image type: {suffix}. Use PDF, JPG, PNG, or WebP")
        raw = await upload.read()
        if len(raw) > 15 * 1024 * 1024:
            raise HTTPException(413, "Each image must be under 15 MB")
        received_bytes += len(raw)
        if received_bytes > MAX_BATCH_BYTES:
            raise HTTPException(413, "A batch must be under 100 MB total")
        remaining = MAX_BATCH_PAGES - len(uploads)
        if remaining <= 0:
            raise HTTPException(413, f"A batch can contain at most {MAX_BATCH_PAGES} pages")
        # Long PDFs take ages to decode. Do it off the event loop so review keeps working.
        expanded = await run_in_threadpool(
            expand_upload,
            upload.filename or "form.jpg",
            raw,
            max_pages=remaining,
            max_output_bytes=MAX_BATCH_BYTES - expanded_bytes,
        )
        expanded_bytes += sum(len(page_bytes) for _, page_bytes in expanded)
        uploads.extend(expanded)
    if len(uploads) > MAX_BATCH_PAGES:
        raise HTTPException(413, f"A batch can contain at most {MAX_BATCH_PAGES} pages")

    if template_id == AUTO:
        stacks, unmatched = await run_in_threadpool(reading.sort_stack, uploads)
    else:
        stacks, unmatched = {template_id: list(range(len(uploads)))}, set()
    batch_ids = await run_in_threadpool(_store_stacks, stacks, unmatched, batch_name, retention, uploads)
    background_tasks.add_task(_read_batches, batch_ids)
    detail = await run_in_threadpool(batch_detail, batch_ids[0])
    if template_id != AUTO:
        return detail
    others = [await run_in_threadpool(batch_detail, batch_id) for batch_id in batch_ids[1:]]
    kept = ("id", "name", "template_id", "total_forms")
    return {**detail, "also_created": [{key: other[key] for key in kept} for other in others], "unmatched_pages": len(unmatched)}


def _store_stacks(
    stacks: dict[str, list[int]], unmatched: set[int], batch_name: str, retention: str, uploads: list[tuple[str, bytes]]
) -> list[str]:
    """One batch for each kind of form in the stack, in the order they first appear."""
    batch_ids = []
    for template_id, positions in stacks.items():
        title = layouts.get(template_id).title
        name = batch_name or title
        if batch_name and len(stacks) > 1:
            name = f"{batch_name[: 117 - len(title)]} ({title})"
        batch_ids.append(_store_batch(template_id, name, retention, uploads, positions, unmatched))
    return batch_ids


def _read_batches(batch_ids: list[str]) -> None:
    for batch_id in batch_ids:
        if batch_id in VOLATILE:
            reading.read_volatile_batch(batch_id)
        else:
            reading.read_saved_batch(batch_id)


def _store_batch(
    template_id: str,
    batch_name: str,
    retention: str,
    uploads: list[tuple[str, bytes]],
    positions: list[int],
    unmatched: set[int],
) -> str:
    """Write the batch and its pages, or hold them in memory, before extraction starts."""
    batch_id = uuid.uuid4().hex[:12]
    batch_dir = storage.UPLOAD_DIR / batch_id
    if retention != "no_retention":
        cipher = open_cipher(create=True)
        cipher_error = workspace_cipher_error(cipher, backfill=False)
        if cipher_error:
            raise KeyRecoveryError(cipher_error)
        batch_dir.mkdir(parents=True, exist_ok=True)
    created_forms: list[dict[str, Any]] = []
    if retention != "no_retention":
        with db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cipher_error = workspace_cipher_error(cipher, conn=conn, backfill=False)
            if cipher_error:
                raise KeyRecoveryError(cipher_error)
            record_workspace_key_check(cipher, conn=conn)
            conn.execute(
                "INSERT INTO batches (id, created_at, name, template_id, retention, status, total_forms, processed_forms) VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
                (batch_id, now(), batch_name, template_id, retention, "processing", len(positions)),
            )
    for position in positions:
        suffix, raw = uploads[position]
        form_id = uuid.uuid4().hex[:12]
        # Dont save filenames from uploads. They can have peoples names and other private stuff.
        # The number is the page's place in the whole stack, so someone can find the paper.
        display_name = f"Form {position + 1}"
        if retention == "no_retention":
            try:
                source_image = Image.open(io.BytesIO(raw))
                media_type = Image.MIME.get(source_image.format or "", "application/octet-stream")
                quality = image_quality_bytes(raw)
            except Exception:
                media_type = "application/octet-stream"
                quality = {"ok": False, "issues": ["file is not a readable image"]}
            if position in unmatched:
                _note_unmatched(quality)
            with volatile_lock:
                VOLATILE_IMAGES[form_id] = raw
                VOLATILE_IMAGE_TYPES[form_id] = media_type
                form_data = {
                    "id": form_id,
                    "filename": display_name,
                    "quality": quality,
                    "status": "queued",
                    "fields": [],
                }
                created_forms.append(form_data)
            continue
        path = batch_dir / f"{form_id}{suffix}"
        path.write_bytes(raw)
        try:
            with Image.open(path) as image:
                quality = image_quality(image)
        except Exception:
            quality = {"ok": False, "issues": ["file is not a readable image"]}
        if position in unmatched:
            _note_unmatched(quality)
        retained_path = str(path)
        with db() as conn:
            conn.execute(
                "INSERT INTO forms (id, batch_id, filename, image_path, quality, status) VALUES (?, ?, ?, ?, ?, ?)",
                (form_id, batch_id, display_name, retained_path, json.dumps(quality), "queued"),
            )
    if retention == "no_retention":
        with volatile_lock:
            VOLATILE[batch_id] = {
                "id": batch_id,
                "created_at": now(),
                "name": batch_name,
                "template_id": template_id,
                "retention": retention,
                "status": "processing",
                "total_forms": len(created_forms),
                "processed_forms": 0,
                "last_field_id": None,
                "repeats": {},
                "forms": created_forms,
            }
    return batch_id


def _note_unmatched(quality: dict[str, Any]) -> None:
    quality.update(ok=False, issues=[*quality.get("issues", []), reading.UNMATCHED])


@app.post("/api/batches/{batch_id}/review-budget", include_in_schema=False)
def removed_review_budget(batch_id: str):
    """Keep removed review-budget URLs from being mistaken for another route."""
    raise HTTPException(404, "Not found")


@app.api_route("/api/batches/{batch_id}/audit", methods=["GET", "POST"], include_in_schema=False)
def removed_audit_surface(batch_id: str):
    """Audit export and write endpoints have been retired."""
    raise HTTPException(404, "Not found")


@app.get("/api/batches/{batch_id}/layout-match")
def match_layout(batch_id: str):
    """Find the layout a page does fit, for a batch uploaded under the wrong one."""
    with db() as conn:
        batch = conn.execute("SELECT template_id FROM batches WHERE id = ?", (batch_id,)).fetchone()
        rows = conn.execute("SELECT image_path, quality FROM forms WHERE batch_id = ? ORDER BY rowid", (batch_id,)).fetchall()
    if not batch:
        raise HTTPException(404, "Batch not found")
    checks = [(row["image_path"], json.loads(row["quality"]).get("alignment", {}).get("ok")) for row in rows]
    # If any page fits, the batch has the right layout and the odd page is something else.
    path = next((Path(path) for path, ok in checks if path and ok is False), None)
    if path is None or not path.exists() or any(ok for _, ok in checks):
        return {"template_id": None}
    others = [template_id for template_id in reading.every_layout() if template_id != batch["template_id"]]
    with Image.open(path) as source:
        return {"template_id": identify(source, others)}


@app.post("/api/batches/{batch_id}/layout")
def change_layout(batch_id: str, choice: LayoutChoice, background_tasks: BackgroundTasks):
    """Read a batch again with another layout. Refused once anyone has reviewed a field."""
    title = template_json(choice.template_id)["title"]
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        batch = conn.execute("SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone()
        if not batch:
            raise HTTPException(404, "Batch not found")
        reviewed = conn.execute(
            "SELECT 1 FROM fields JOIN forms ON forms.id = fields.form_id WHERE batch_id = ? AND fields.status != 'pending'",
            (batch_id,),
        ).fetchone()
        if reviewed:
            raise HTTPException(409, "Some answers are already reviewed. Undo them, or upload the scans again as a new batch.")
        forms = conn.execute("SELECT id, image_path, quality FROM forms WHERE batch_id = ?", (batch_id,)).fetchall()
        if not forms or any(not form["image_path"] or not Path(form["image_path"]).exists() for form in forms):
            raise HTTPException(409, "The scans are no longer here. Upload them again with the right layout.")
        for form in forms:
            quality = reading.forget_layout(json.loads(form["quality"]))
            conn.execute("UPDATE forms SET quality = ?, status = 'queued' WHERE id = ?", (json.dumps(quality), form["id"]))
        old = layouts.find(batch["template_id"])
        name = title if old and batch["name"] == old.title else batch["name"]
        conn.execute(
            "UPDATE batches SET template_id = ?, name = ?, status = 'processing', processed_forms = 0, last_field_id = NULL, repeats_enc = '' WHERE id = ?",
            (choice.template_id, name, batch_id),
        )
    background_tasks.add_task(_read_batches, [batch_id])
    return batch_detail(batch_id)


@app.post("/api/batches/{batch_id}/cursor")
def update_cursor(batch_id: str, cursor: CursorRequest):
    """Persist current review field so a closed tab resumes at the same place."""
    if batch_id in VOLATILE:
        with volatile_lock:
            batch = VOLATILE.get(batch_id)
            if not batch:
                raise HTTPException(404, "Batch not found")
            fields = {field["id"] for form in batch["forms"] for field in form["fields"]}
            if cursor.field_id is not None and cursor.field_id not in fields:
                raise HTTPException(400, "Field does not belong to this batch")
            batch["last_field_id"] = cursor.field_id
            return {"ok": True, "last_field_id": cursor.field_id}
    with db() as conn:
        if not conn.execute("SELECT 1 FROM batches WHERE id = ?", (batch_id,)).fetchone():
            raise HTTPException(404, "Batch not found")
        if (
            cursor.field_id is not None
            and not conn.execute(
                """SELECT 1 FROM fields
            JOIN forms ON forms.id = fields.form_id WHERE fields.id = ? AND forms.batch_id = ?""",
                (cursor.field_id, batch_id),
            ).fetchone()
        ):
            raise HTTPException(400, "Field does not belong to this batch")
        conn.execute("UPDATE batches SET last_field_id = ? WHERE id = ?", (cursor.field_id, batch_id))
    return {"ok": True, "last_field_id": cursor.field_id}


@app.get("/api/batches")
def list_batches():
    return batch_list()


@app.get("/api/batches/{batch_id}")
def get_batch(batch_id: str):
    return batch_detail(batch_id)


@app.get("/api/batches/{batch_id}/progress")
def get_progress(batch_id: str):
    return progress(batch_id)


@app.post("/api/batches/{batch_id}/repeat")
def repeat_answer(batch_id: str, request: saving.RepeatRequest):
    return saving.repeat_answer(batch_id, request)


@app.get("/api/forms/{form_id}")
def get_form(form_id: str):
    return form_detail(form_id)


@app.get("/api/forms/{form_id}/page")
def form_page(form_id: str):
    """The whole page, lined up with its form, so one request serves every strip on the sheet."""
    picture, _, _ = reading.page_picture(form_id)
    return Response(picture, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/forms/{form_id}/decisions")
def save_form(form_id: str, request: saving.SaveRequest, x_tally_reviewer: str = Header(default="local-user")):
    return saving.save_form(form_id, request, x_tally_reviewer)


@app.post("/api/forms/{form_id}/undo")
def undo_form(form_id: str, x_tally_reviewer: str = Header(default="local-user")):
    return saving.undo_form(form_id, x_tally_reviewer)


@app.get("/api/forms/{form_id}/image")
def form_image(form_id: str):
    with volatile_lock:
        volatile_image = VOLATILE_IMAGES.get(form_id)
    if volatile_image is not None:
        with volatile_lock:
            media_type = VOLATILE_IMAGE_TYPES.get(form_id, "application/octet-stream")
        return Response(content=volatile_image, media_type=media_type, headers={"Cache-Control": "no-store"})
    with db() as conn:
        row = conn.execute("SELECT image_path FROM forms WHERE id = ?", (form_id,)).fetchone()
    if not row or not row["image_path"] or not Path(row["image_path"]).exists():
        raise HTTPException(404, reading.SCAN_GONE)
    return FileResponse(row["image_path"], headers={"Cache-Control": "no-store"})


@app.get("/api/forms/{form_id}/fields/{field_id}/context")
def field_context(form_id: str, field_id: str, tight: bool = False):
    """One field with a little of the page around it, or the whole page if it did not line up."""
    with volatile_lock:
        found = volatile_form(form_id)
        bbox = next((field["bbox"] for field in found[1]["fields"] if field["field_id"] == field_id), None) if found else None
    if not found:
        with db() as conn:
            row = conn.execute("SELECT bbox FROM fields WHERE form_id = ? AND field_id = ?", (form_id, field_id)).fetchone()
        bbox = json.loads(row["bbox"]) if row else None
    if bbox is None:
        raise HTTPException(404, "Field not found")
    picture, quality, template_id = reading.page_picture(form_id)
    if not pages.is_aligned(quality, template_id):
        return Response(picture, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
    crop = pages.crop_field(picture, bbox, layouts.get(template_id).image_size, tight)
    return Response(crop, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.post("/api/fields/{field_pk}/lock")
def lock_field(field_pk: str, request: LockRequest, x_tally_lock_token: str | None = Header(default=None)):
    token = x_tally_lock_token or secrets.token_urlsafe(24)
    expires_at = time.time() + 300
    with volatile_lock:
        volatile_exists = any(
            field["id"] == field_pk
            for batch in VOLATILE.values()
            for form in batch["forms"]
            for field in form["fields"]
        )
        if volatile_exists:
            existing = VOLATILE_LOCKS.get(field_pk)
            if (
                existing
                and existing["expires_at"] > time.time()
                and existing["token"] != token
                and existing["reviewer"] != request.reviewer  # closing a tab shouldnt lock the same person out
            ):
                raise HTTPException(409, f"Field is being reviewed by {existing['reviewer']}")
            VOLATILE_LOCKS[field_pk] = {
                "field_id": field_pk,
                "token": token,
                "reviewer": request.reviewer,
                "expires_at": expires_at,
            }
            return {
                "ok": True,
                "field_id": field_pk,
                "token": token,
                "reviewer": request.reviewer,
                "expires_at": expires_at,
            }
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not volatile_exists and not conn.execute("SELECT 1 FROM fields WHERE id = ?", (field_pk,)).fetchone():
            raise HTTPException(404, "Field not found")
        existing = conn.execute("SELECT * FROM field_locks WHERE field_id = ?", (field_pk,)).fetchone()
        if (
                existing
                and existing["expires_at"] > time.time()
                and existing["token"] != token
                and existing["reviewer"] != request.reviewer  # closing a tab shouldnt lock the same person out
            ):
            raise HTTPException(409, f"Field is being reviewed by {existing['reviewer']}")
        conn.execute(
            "INSERT OR REPLACE INTO field_locks (field_id, token, reviewer, expires_at) VALUES (?, ?, ?, ?)",
            (field_pk, token, request.reviewer, expires_at),
        )
    return {"ok": True, "field_id": field_pk, "token": token, "reviewer": request.reviewer, "expires_at": expires_at}


@app.delete("/api/fields/{field_pk}/lock")
def unlock_field(field_pk: str, x_tally_lock_token: str | None = Header(default=None)):
    with volatile_lock:
        held = VOLATILE_LOCKS.get(field_pk)
        if held:
            if not x_tally_lock_token or held["token"] != x_tally_lock_token:
                raise HTTPException(409, "Lock token does not match")
            VOLATILE_LOCKS.pop(field_pk, None)
            return {"ok": True, "field_id": field_pk}
    with db() as conn:
        row = conn.execute("SELECT token FROM field_locks WHERE field_id = ?", (field_pk,)).fetchone()
        if row and (not x_tally_lock_token or row["token"] != x_tally_lock_token):
            raise HTTPException(409, "Lock token does not match")
        conn.execute("DELETE FROM field_locks WHERE field_id = ?", (field_pk,))
    return {"ok": True, "field_id": field_pk}


@app.post("/api/fields/{field_pk}/decision")
def decide(
    field_pk: str,
    decision: saving.Decision,
    x_tally_lock_token: str | None = Header(default=None),
    x_tally_reviewer: str = Header(default="local-user"),
):
    return saving.decide(field_pk, decision, x_tally_lock_token, x_tally_reviewer)


@app.post("/api/batches/{batch_id}/confirm")
def confirm_glanced(batch_id: str, request: saving.ConfirmRequest):
    return saving.confirm_glanced(batch_id, request)


@app.get("/api/batches/{batch_id}/export")
def export_batch(
    batch_id: str,
    format: str = "csv",
    columns: str | None = Query(default=None),
    headings: str = "ids",
    include_meta: bool = True,
    people: bool = False,
    split_names: bool = False,
):
    detail = batch_detail(batch_id)
    if format not in {"csv", "xlsx"}:
        raise HTTPException(400, "format must be csv or xlsx")
    if detail["status"] == "processing":
        raise HTTPException(409, "Batch is still processing; export is ready when extraction finishes")
    if not detail.get("forms") or any(form["status"] == "error" or not form["fields"] for form in detail["forms"]):
        raise HTTPException(
            409, "Some forms have no extracted fields. Remove failed forms and upload readable images before exporting."
        )
    if detail["pending_review"]:
        raise HTTPException(409, f"Review {detail['pending_review']} fields before export")
    if headings not in {"ids", "labels"}:
        raise HTTPException(400, "headings must be ids or labels")
    try:
        table = build_table(
            detail["forms"],
            headings=headings,
            columns=columns,
            include_meta=include_meta,
            people=people,
            split_names=split_names,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    try:
        payload, media_type = (
            to_csv(table, headings) if format == "csv" else to_xlsx(table, include_meta=include_meta)
        )
    except (ImportError, RuntimeError) as exc:
        raise HTTPException(503, str(exc)) from exc
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return Response(
        payload,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="tally-{batch_id}-{stamp}.{format}"'},
    )


@app.delete("/api/batches/{batch_id}")
def delete_batch(batch_id: str):
    deleted_at = now()
    with volatile_lock:
        batch = VOLATILE.get(batch_id)
        if batch:
            pages.PAGES.drop(form["id"] for form in batch["forms"])
            for form in batch["forms"]:
                VOLATILE_IMAGES.pop(form["id"], None)
                VOLATILE_IMAGE_TYPES.pop(form["id"], None)
                for field in form["fields"]:
                    VOLATILE_HISTORY.pop(field["id"], None)
                    VOLATILE_LOCKS.pop(field["id"], None)
            VOLATILE.pop(batch_id, None)
            return {
                "ok": True,
                "deleted": batch_id,
                "deletion_receipt": {
                    "deleted_at": deleted_at,
                    "batch_id": batch_id,
                    "forms": len(batch["forms"]),
                    "images_removed": True,
                },
            }
    with db() as conn:
        row = conn.execute("SELECT id FROM batches WHERE id = ?", (batch_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Batch not found")
        form_rows = conn.execute(
            "SELECT id, image_path FROM forms WHERE batch_id = ? AND image_path IS NOT NULL", (batch_id,)
        ).fetchall()
    removed_form_ids, failed_paths = remove_batch_files(
        batch_id, [(item["id"], item["image_path"]) for item in form_rows]
    )
    if removed_form_ids and failed_paths:
        with db() as conn:
            placeholders = ",".join("?" for _ in removed_form_ids)
            conn.execute(f"UPDATE forms SET image_path = NULL WHERE id IN ({placeholders})", removed_form_ids)
    batch_dir = storage.UPLOAD_DIR / batch_id
    images_removed = (
        not failed_paths
        and not batch_dir.exists()
        and all(not Path(item["image_path"]).exists() for item in form_rows)
    )
    if not images_removed:
        return JSONResponse(
            {
                "detail": "Could not remove all retained scan images. Check permissions on the upload folder and retry deletion.",
                "ok": False,
                "deleted": False,
                "deletion_receipt": {
                    "deleted_at": deleted_at,
                    "batch_id": batch_id,
                    "images_removed": False,
                    "remaining_files": failed_paths,
                },
            },
            status_code=503,
        )
    with db() as conn:
        conn.execute(
            "DELETE FROM field_history WHERE field_id IN (SELECT fields.id FROM fields JOIN forms ON forms.id = fields.form_id WHERE forms.batch_id = ?)",
            (batch_id,),
        )
        conn.execute(
            "DELETE FROM field_locks WHERE field_id IN (SELECT id FROM fields WHERE form_id IN (SELECT id FROM forms WHERE batch_id = ?))",
            (batch_id,),
        )
        conn.execute("DELETE FROM batches WHERE id = ?", (batch_id,))
        remaining_batches = conn.execute("SELECT 1 FROM batches LIMIT 1").fetchone()
        if not remaining_batches:
            conn.execute("DELETE FROM workspace_meta WHERE key = ?", (KEY_CHECK_NAME,))
    return {
        "ok": True,
        "deleted": batch_id,
        "deletion_receipt": {"deleted_at": deleted_at, "batch_id": batch_id, "images_removed": True},
    }


@app.delete("/api/forms/{form_id}")
def delete_form(form_id: str):
    deleted_at = now()
    with volatile_lock:
        for batch_id, batch in VOLATILE.items():
            match = next((form for form in batch["forms"] if form["id"] == form_id), None)
            if match:
                pages.PAGES.drop([form_id])
                field_ids = [field["id"] for field in match["fields"]]
                for field_id in field_ids:
                    VOLATILE_HISTORY.pop(field_id, None)
                    VOLATILE_LOCKS.pop(field_id, None)
                VOLATILE_IMAGES.pop(form_id, None)
                VOLATILE_IMAGE_TYPES.pop(form_id, None)
                batch["forms"].remove(match)
                count_volatile_progress(batch)
                return {
                    "ok": True,
                    "form_id": form_id,
                    "batch_id": batch_id,
                    "deleted_fields": len(field_ids),
                    "image_removed": True,
                    "deletion_receipt": {
                        "deleted_at": deleted_at,
                        "form_id": form_id,
                        "fields": len(field_ids),
                        "image_removed": True,
                    },
                }
    with db() as conn:
        form = conn.execute("SELECT id, batch_id, image_path FROM forms WHERE id = ?", (form_id,)).fetchone()
        if not form:
            raise HTTPException(404, "Form not found")
    pages.PAGES.drop([form_id])
    if form["image_path"]:
        path = Path(form["image_path"])
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        if path.exists():
            return JSONResponse(
                {
                    "detail": "Could not remove the form image. Check permissions on the upload folder and retry deletion.",
                    "ok": False,
                    "form_id": form_id,
                    "batch_id": form["batch_id"],
                    "image_removed": False,
                    "deletion_receipt": {
                        "deleted_at": deleted_at,
                        "form_id": form_id,
                        "image_removed": False,
                    },
                },
                status_code=503,
            )
        parent = path.parent
        try:
            if parent.exists() and not any(parent.iterdir()):
                parent.rmdir()
        except OSError:
            logger.warning("Removed form %s image, but could not remove empty folder %s", form_id, parent)
    with db() as conn:
        form_row = conn.execute("SELECT id, batch_id FROM forms WHERE id = ?", (form_id,)).fetchone()
        if not form_row:
            raise HTTPException(404, "Form not found")
        field_ids = [
            row["id"] for row in conn.execute("SELECT id FROM fields WHERE form_id = ?", (form_id,)).fetchall()
        ]
        if field_ids:
            placeholders = ",".join("?" for _ in field_ids)
            conn.execute(
                f"DELETE FROM field_history WHERE field_id IN ({placeholders})", field_ids
            )
            conn.execute(f"DELETE FROM field_locks WHERE field_id IN ({placeholders})", field_ids)
        conn.execute("DELETE FROM forms WHERE id = ?", (form_id,))
        count_progress(conn, form_row["batch_id"])
    # If you delete the last unchecked form, the rest are done.
    cleanup_warning = delete_scans_if_reviewed(form["batch_id"])
    response: dict[str, Any] = {
        "ok": True,
        "form_id": form_id,
        "batch_id": form["batch_id"],
        "deleted_fields": len(field_ids),
        "image_removed": True,
        "deletion_receipt": {
            "deleted_at": deleted_at,
            "form_id": form_id,
            "fields": len(field_ids),
            "image_removed": True,
        },
    }
    if cleanup_warning:
        response["cleanup_warning"] = cleanup_warning
    return response


PAGE_FILES = {
    "/": "index.html",
    "/app": "app.html",
    "/demo": "demo.html",
    "/help": "help.html",
    "/privacy": "privacy.html",
    "/404": "404.html",
}
ASSET_FILES = {
    "app.js",
    "layouts.js",
    "review.js",
    "icon.svg",
    "icon-192.png",
    "icon-512.png",
    "apple-touch-icon.png",
    "og.png",
    "forms/pantry_intake.pdf",
    "forms/event_signin.pdf",
    "forms/survey_8q.pdf",
}


@app.exception_handler(404)
async def not_found(request, exc):
    if not request.url.path.startswith("/api/") and (FRONTEND / "404.html").is_file():
        return FileResponse(FRONTEND / "404.html", status_code=404)
    return JSONResponse({"detail": "Not found"}, status_code=404)


def _page_response(filename: str):
    path = FRONTEND / filename
    if not path.is_file():
        raise HTTPException(404, "Page has not been built")
    return FileResponse(path)


def serve_page(filename: str):
    def page():
        return _page_response(filename)

    return page


for route_path, filename in PAGE_FILES.items():
    app.add_api_route(route_path, serve_page(filename), methods=["GET"], include_in_schema=False)


@app.get("/{asset_path:path}", include_in_schema=False)
def static_asset(asset_path: str):
    candidate = (FRONTEND / asset_path).resolve()
    example = re.fullmatch(r"examples/[a-z0-9-]+\.webp", asset_path)
    if (asset_path in ASSET_FILES or example) and candidate == FRONTEND.resolve() / asset_path and candidate.is_file():
        return FileResponse(candidate)
    if asset_path.startswith("_next/static/") and ".." not in Path(asset_path).parts and not asset_path.lower().endswith(".map"):
        next_root = (FRONTEND / "_next" / "static").resolve()
        if candidate.is_relative_to(next_root) and candidate.is_file():
            return FileResponse(candidate)
    raise HTTPException(404, "Not found")
