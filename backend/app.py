from __future__ import annotations

import base64
import importlib.util
import io
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from PIL import Image
from pydantic import BaseModel, Field
from starlette.formparsers import MultiPartParser

from backend import forms as form_files
from backend.exporting import build_table, has_people_rows, has_whole_names, people_count, to_csv, to_xlsx
from backend.extraction import HANDWRITING, TESSERACT, VISION, engines_ready, extract_fields
from backend.imaging import (
    CROP_GUESS,
    HEIC_SUFFIXES,
    MAX_BATCH_BYTES,
    MAX_BATCH_PAGES,
    expand_upload,
    image_quality,
    image_quality_bytes,
    reads_heic,
    trim_blank_right,
)
from backend.security import LocalRequestGuard, UploadBodyLimit, configured_access_token
from eval import layouts
from eval.alignment import align_to_template, fields_outside, warp_to_template
from eval.handwriting import load_confidence
from eval.pipeline import normalize_value
from tools.synth.templates import TEMPLATES

ROOT = Path(__file__).resolve().parents[1]
APP_VERSION = "0.5.0"
SAMPLE_DIR = ROOT / "samples"
SAMPLE_MANIFEST = SAMPLE_DIR / "manifest.json"
DATA_DIR = Path(os.environ.get("TALLY_DATA_DIR", ROOT / ".tally-data"))
UPLOAD_DIR = DATA_DIR / "uploads"
TEMP_DIR = DATA_DIR / "tmp"
DB_PATH = DATA_DIR / "tally.sqlite3"
KEY_PATH = DATA_DIR / ".key"
FRONTEND = ROOT / "frontend" / "out"
logger = logging.getLogger("tally")
DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
TEMP_DIR.mkdir(parents=True, exist_ok=True)
tempfile.tempdir = str(TEMP_DIR)
# Uploads max out at 15 MB each. Keep multipart stuff in memory so no-retention
# requests dont dump the original image into some temp folder.
MultiPartParser.spool_max_size = MAX_BATCH_BYTES + 1024 * 1024
try:
    os.chmod(DATA_DIR, 0o700)
    os.chmod(UPLOAD_DIR, 0o700)
    os.chmod(TEMP_DIR, 0o700)
except OSError:
    pass


class Decision(BaseModel):
    action: str = Field(pattern="^(confirm|correct|blank|illegible|undo)$")
    value: str | None = None


class LayoutChoice(BaseModel):
    template_id: str = Field(max_length=80)


class LockRequest(BaseModel):
    reviewer: str = Field(default="local-user", pattern=r"^(local-user|reviewer-[A-Za-z0-9_-]{1,40})$")


class CursorRequest(BaseModel):
    field_id: str | None = Field(default=None, max_length=200)


class KeyRecoveryError(RuntimeError):
    """Raised when retained encrypted values cannot be decrypted with the local key."""


_CIPHER_LOCK = threading.RLock()
_CIPHER_KEY_BYTES: bytes | None = None
CIPHER = None
VOLATILE: dict[str, dict[str, Any]] = {}
VOLATILE_IMAGES: dict[str, bytes] = {}
VOLATILE_IMAGE_TYPES: dict[str, str] = {}
VOLATILE_HISTORY: dict[str, list[dict[str, Any]]] = {}
VOLATILE_LOCKS: dict[str, dict[str, Any]] = {}
_volatile_lock = threading.RLock()


def _is_fernet_token(value: str | None) -> bool:
    if not value:
        return False
    if value.startswith("gAAAAA"):
        return True
    if len(value) < 100 or not value.startswith("gA"):
        return False
    try:
        raw = base64.urlsafe_b64decode(value.encode("ascii"))
    except Exception:
        return False
    return len(raw) >= 73 and raw[0] == 0x80 and (len(raw) - 57) % 16 == 0


_KEY_CHECK_NAME = "workspace_key_check"
_KEY_CHECK_VALUE = "tally-workspace-key-v1"


def _has_encrypted_rows(conn: sqlite3.Connection | None = None) -> bool:
    if conn is None and not DB_PATH.exists():
        return False
    try:
        if conn is not None:
            row = conn.execute("SELECT value FROM workspace_meta WHERE key = ?", (_KEY_CHECK_NAME,)).fetchone()
            if row and _is_fernet_token(row["value"]):
                return True
            for table in ("fields", "field_history"):
                rows = conn.execute(
                    f"SELECT extracted_enc, normalized FROM {table} WHERE extracted_enc != '' OR normalized != ''"
                ).fetchall()
                for row in rows:
                    if _is_fernet_token(row["extracted_enc"]) or _is_fernet_token(row["normalized"]):
                        return True
            return False
        with db() as own_conn:
            return _has_encrypted_rows(own_conn)
    except sqlite3.Error as exc:
        raise KeyRecoveryError("Could not verify workspace encryption state; retry when the database is available.") from exc


def _workspace_cipher_error(
    cipher,
    *,
    conn: sqlite3.Connection | None = None,
    backfill: bool = False,
) -> str | None:
    """Ensure the active Fernet cipher matches any existing encrypted workspace state."""
    if cipher is None:
        return "Encrypted storage is unavailable. Choose memory-only mode or repair the local encryption key before uploading."
    if conn is None and not DB_PATH.exists():
        return None
    try:
        if conn is None:
            with db() as own_conn:
                return _workspace_cipher_error(cipher, conn=own_conn, backfill=backfill)
        check_row = conn.execute("SELECT value FROM workspace_meta WHERE key = ?", (_KEY_CHECK_NAME,)).fetchone()
        tokens: list[str] = []
        if check_row and _is_fernet_token(check_row["value"]):
            tokens.append(check_row["value"])
        for table in ("fields", "field_history"):
            rows = conn.execute(
                f"SELECT extracted_enc, normalized FROM {table} WHERE extracted_enc != '' OR normalized != ''"
            ).fetchall()
            for row in rows:
                for col in ("extracted_enc", "normalized"):
                    val = row[col]
                    if _is_fernet_token(val):
                        tokens.append(val)
                        break
                if len(tokens) >= 8:
                    break
        for token in tokens:
            try:
                cipher.decrypt(token.encode())
            except Exception:
                return (
                    "The current local encryption key does not match existing retained batches in this workspace. "
                    "Restore the original .key file or delete existing batches before uploading."
                )
        if backfill and not check_row:
            has_batches = conn.execute("SELECT 1 FROM batches LIMIT 1").fetchone() is not None
            if tokens or has_batches:
                _record_workspace_key_check(cipher, conn=conn)
    except sqlite3.Error as exc:
        raise KeyRecoveryError("Could not verify workspace encryption state; retry when the database is available.") from exc
    return None


def _record_workspace_key_check(cipher, *, conn: sqlite3.Connection | None = None) -> None:
    if conn is None:
        with db() as own_conn:
            _record_workspace_key_check(cipher, conn=own_conn)
        return
    existing = conn.execute("SELECT 1 FROM workspace_meta WHERE key = ?", (_KEY_CHECK_NAME,)).fetchone()
    if not existing:
        conn.execute(
            "INSERT OR REPLACE INTO workspace_meta (key, value) VALUES (?, ?)",
            (_KEY_CHECK_NAME, cipher.encrypt(_KEY_CHECK_VALUE.encode()).decode()),
        )


def _cipher(*, create: bool = False):
    """Load the local encryption key, creating it only when retained data is written."""
    global CIPHER, _CIPHER_KEY_BYTES
    with _CIPHER_LOCK:
        try:
            from cryptography.fernet import Fernet

            if not KEY_PATH.exists():
                if _CIPHER_KEY_BYTES is not None:
                    CIPHER = None
                    _CIPHER_KEY_BYTES = None
                elif CIPHER is not None:
                    return CIPHER
                if not create or _has_encrypted_rows():
                    return None
                key_bytes = Fernet.generate_key()
                KEY_PATH.write_bytes(key_bytes)
                try:
                    os.chmod(KEY_PATH, 0o600)
                except OSError:
                    pass
                CIPHER = Fernet(key_bytes)
                _CIPHER_KEY_BYTES = key_bytes
                return CIPHER
            key_bytes = KEY_PATH.read_bytes()
            if key_bytes == _CIPHER_KEY_BYTES and CIPHER is not None:
                return CIPHER
            fernet = Fernet(key_bytes)
            CIPHER = fernet
            _CIPHER_KEY_BYTES = key_bytes
            return fernet
        except KeyRecoveryError:
            raise
        except Exception:
            CIPHER = None
            _CIPHER_KEY_BYTES = None
            return None


def enc(value: str, *, conn: sqlite3.Connection | None = None) -> str:
    cipher = _cipher(create=True)
    mismatch = _workspace_cipher_error(cipher, conn=conn, backfill=True)
    if mismatch:
        raise KeyRecoveryError(mismatch)
    return cipher.encrypt(value.encode()).decode()


def dec(value: str | None) -> str:
    if not value:
        return ""
    if value.startswith("plain:"):
        return value[6:]
    if not _is_fernet_token(value):
        return value
    cipher = _cipher()
    if cipher is None:
        raise KeyRecoveryError(
            "Local encryption key is missing or unreadable. Restore the original .key file to recover retained values."
        )
    try:
        return cipher.decrypt(value.encode()).decode()
    except Exception as exc:
        raise KeyRecoveryError(
            "Retained values could not be decrypted with the current local key. Restore the original .key file."
        ) from exc


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA secure_delete = ON")  # deleted rows are overwritten, not left in free pages
    return conn


def init_db():
    with db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS batches (
                id TEXT PRIMARY KEY, created_at TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', template_id TEXT NOT NULL,
                retention TEXT NOT NULL, status TEXT NOT NULL, total_forms INTEGER NOT NULL,
                reviewed_fields INTEGER NOT NULL DEFAULT 0,
                processed_forms INTEGER NOT NULL DEFAULT 0, last_field_id TEXT
            );
            CREATE TABLE IF NOT EXISTS forms (
                id TEXT PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
                filename TEXT NOT NULL, image_path TEXT, quality TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'ready'
            );
            CREATE TABLE IF NOT EXISTS fields (
                id TEXT PRIMARY KEY, form_id TEXT NOT NULL REFERENCES forms(id) ON DELETE CASCADE,
                field_id TEXT NOT NULL, label TEXT NOT NULL, field_type TEXT NOT NULL,
                bbox TEXT NOT NULL, extracted_enc TEXT NOT NULL DEFAULT '',
                normalized TEXT NOT NULL DEFAULT '', confidence REAL NOT NULL DEFAULT 0,
                flagged INTEGER NOT NULL DEFAULT 1, status TEXT NOT NULL DEFAULT 'pending',
                reviewed_at TEXT, reviewer TEXT NOT NULL DEFAULT 'local-user',
                tier TEXT NOT NULL DEFAULT 'check',
                UNIQUE(form_id, field_id)
            );
            CREATE TABLE IF NOT EXISTS field_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                field_id TEXT NOT NULL,
                extracted_enc TEXT NOT NULL,
                normalized TEXT NOT NULL,
                status TEXT NOT NULL,
                reviewed_at TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS field_locks (
                field_id TEXT PRIMARY KEY, token TEXT NOT NULL, reviewer TEXT NOT NULL,
                expires_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS workspace_meta (
                key TEXT PRIMARY KEY, value TEXT NOT NULL
            );
            """
        )
        columns = {row[1] for row in conn.execute("PRAGMA table_info(batches)")}
        if "name" not in columns:
            conn.execute("ALTER TABLE batches ADD COLUMN name TEXT NOT NULL DEFAULT ''")
        if "processed_forms" not in columns:
            conn.execute("ALTER TABLE batches ADD COLUMN processed_forms INTEGER NOT NULL DEFAULT 0")
        if "last_field_id" not in columns:
            conn.execute("ALTER TABLE batches ADD COLUMN last_field_id TEXT")
        # These review budget/audit bits arent used now. Keep undo history though.
        for legacy_column in ("review_share", "spotcheck_ids"):
            if legacy_column in columns:
                conn.execute(f"ALTER TABLE batches DROP COLUMN {legacy_column}")
        if "tier" not in {row[1] for row in conn.execute("PRAGMA table_info(fields)")}:
            # Old model scores arent calibrated, so these fields still get checked one by one.
            conn.execute("ALTER TABLE fields ADD COLUMN tier TEXT NOT NULL DEFAULT 'check'")
        conn.execute("UPDATE fields SET flagged = 1 WHERE status = 'pending'")
        conn.execute("DROP TABLE IF EXISTS audit")


init_db()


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
    worker = threading.Thread(target=_resume_processing_batches, name="tally-resume", daemon=True)
    worker.start()
    threading.Thread(target=VISION.warm_up, name="tally-warm-up", daemon=True).start()
    yield


app = FastAPI(title="Tally", version=APP_VERSION, lifespan=lifespan)
app.add_middleware(UploadBodyLimit)
app.add_middleware(LocalRequestGuard)


@app.exception_handler(KeyRecoveryError)
async def key_recovery_error(request, exc: KeyRecoveryError):
    return JSONResponse({"detail": str(exc)}, status_code=503)


def now():
    return datetime.now(UTC).isoformat()


def engine_note():
    if not engines_ready():
        return "No local reader is ready. Values can still be typed during review."
    if not VISION.available:
        return "Apple Vision is unavailable. Check names and free text closely."
    return "Digits and text are read on this computer."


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


CUT_OFF = "part of the form is outside the picture"


def _record_alignment(quality: dict[str, Any], aligned, template_id: str) -> None:
    quality["alignment"] = {
        "ok": aligned.ok,
        "inliers": aligned.inliers,
        "note": aligned.note,
        "matrix": aligned.matrix,
        "rotation": aligned.rotation,
    }
    issues = quality.get("issues", [])
    if aligned.ok:
        # Dark edges are only a guess at cropping. Now the page position is known, so check it.
        issues = [issue for issue in issues if issue != CROP_GUESS]
        missing = fields_outside(template_id, aligned.matrix)
        if missing:
            named = ", ".join(missing[:3]) + (f" and {len(missing) - 3} more" if len(missing) > 3 else "")
            issues.append(f"{CUT_OFF} ({named}). Retake it with all four corners showing")
    else:
        issues = [*issues, aligned.note]
    quality["issues"] = issues
    quality["ok"] = not issues


def _extract_fields(form_id: str, batch_id: str, path: Path | None, template_id: str):
    image = None
    if path and path.exists():
        try:
            image = Image.open(path).convert("RGB")
        except Exception:
            image = None
    if image:
        aligned = align_to_template(image, template_id)
        image = aligned.image if aligned.ok else None
        with db() as conn:
            row = conn.execute("SELECT quality FROM forms WHERE id = ?", (form_id,)).fetchone()
            if not row:
                return
            quality = json.loads(row["quality"])
            _record_alignment(quality, aligned, template_id)
            conn.execute("UPDATE forms SET quality = ? WHERE id = ?", (json.dumps(quality), form_id))
    # OCR can take a while. Dont hold up SQLite writes so someone can save while
    # another batch is still being read.
    new_fields = extract_fields(form_id, template_id, image)
    with db() as conn:
        if not conn.execute("SELECT 1 FROM forms WHERE id = ?", (form_id,)).fetchone():
            return
        old_ids = [row["id"] for row in conn.execute("SELECT id FROM fields WHERE form_id = ?", (form_id,)).fetchall()]
        if old_ids:
            placeholders = ",".join("?" for _ in old_ids)
            conn.execute(f"DELETE FROM field_history WHERE field_id IN ({placeholders})", old_ids)
            conn.execute("DELETE FROM fields WHERE form_id = ?", (form_id,))
        for field in new_fields:
            conn.execute(
                """INSERT OR REPLACE INTO fields
                (id, form_id, field_id, label, field_type, bbox, extracted_enc, normalized, confidence, flagged, status, tier)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    field["id"],
                    form_id,
                    field["field_id"],
                    field["label"],
                    field["field_type"],
                    json.dumps(field["bbox"]),
                    enc(field["extracted"], conn=conn),
                    enc(field["normalized"], conn=conn),
                    field["confidence"],
                    int(field["flagged"]),
                    field["status"],
                    field["tier"],
                ),
            )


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
    storage_paths = (DATA_DIR, UPLOAD_DIR, TEMP_DIR)
    storage_ready = all(path.exists() and os.access(path, os.W_OK) for path in storage_paths)
    cipher_ready = _cipher() is not None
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
    with _volatile_lock:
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
    template_json(template_id)
    batch_name = " ".join(batch_name.split())[:120]
    if not batch_name:
        batch_name = layouts.get(template_id).title
    if retention != "no_retention":
        cipher = _cipher(create=False)
        if cipher is not None:
            cipher_error = _workspace_cipher_error(cipher, backfill=False)
            if cipher_error:
                raise HTTPException(503, cipher_error)
        elif _has_encrypted_rows():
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

    batch_id = await run_in_threadpool(_store_batch, template_id, batch_name, retention, uploads)
    if retention == "no_retention":
        background_tasks.add_task(_process_volatile_batch, batch_id)
        return volatile_detail(batch_id)
    background_tasks.add_task(_process_persistent_batch, batch_id)
    return batch_detail(batch_id)


def _store_batch(template_id: str, batch_name: str, retention: str, uploads: list[tuple[str, bytes]]) -> str:
    """Write the batch and its pages, or hold them in memory, before extraction starts."""
    batch_id = uuid.uuid4().hex[:12]
    batch_dir = UPLOAD_DIR / batch_id
    if retention != "no_retention":
        cipher = _cipher(create=True)
        cipher_error = _workspace_cipher_error(cipher, backfill=False)
        if cipher_error:
            raise KeyRecoveryError(cipher_error)
        batch_dir.mkdir(parents=True, exist_ok=True)
    created_forms: list[dict[str, Any]] = []
    if retention != "no_retention":
        with db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cipher_error = _workspace_cipher_error(cipher, conn=conn, backfill=False)
            if cipher_error:
                raise KeyRecoveryError(cipher_error)
            _record_workspace_key_check(cipher, conn=conn)
            conn.execute(
                "INSERT INTO batches (id, created_at, name, template_id, retention, status, total_forms, processed_forms) VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
                (batch_id, now(), batch_name, template_id, retention, "processing", len(uploads)),
            )
    for index, (suffix, raw) in enumerate(uploads):
        form_id = uuid.uuid4().hex[:12]
        # Dont save filenames from uploads. They can have peoples names and other private stuff.
        display_name = f"Form {index + 1}"
        if retention == "no_retention":
            try:
                source_image = Image.open(io.BytesIO(raw))
                media_type = Image.MIME.get(source_image.format or "", "application/octet-stream")
                quality = image_quality_bytes(raw)
            except Exception:
                media_type = "application/octet-stream"
                quality = {"ok": False, "issues": ["file is not a readable image"]}
            with _volatile_lock:
                VOLATILE_IMAGES[form_id] = raw
                VOLATILE_IMAGE_TYPES[form_id] = media_type
                form_data = {
                    "id": form_id,
                    "filename": display_name or f"Form {index + 1}",
                    "quality": quality,
                    "status": "queued",
                    "fields": [],
                }
                created_forms.append(form_data)
            continue
        path = batch_dir / f"{form_id}{suffix}"
        path.write_bytes(raw)
        with Image.open(path) as image:
            quality = image_quality(image)
        retained_path = str(path)
        with db() as conn:
            conn.execute(
                "INSERT INTO forms (id, batch_id, filename, image_path, quality, status) VALUES (?, ?, ?, ?, ?, ?)",
                (form_id, batch_id, display_name or f"Form {index + 1}", retained_path, json.dumps(quality), "queued"),
            )
    if retention == "no_retention":
        with _volatile_lock:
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
                "forms": created_forms,
            }
    return batch_id


@app.post("/api/batches/{batch_id}/review-budget", include_in_schema=False)
def removed_review_budget(batch_id: str):
    """Keep removed review-budget URLs from being mistaken for another route."""
    raise HTTPException(404, "Not found")


@app.api_route("/api/batches/{batch_id}/audit", methods=["GET", "POST"], include_in_schema=False)
def removed_audit_surface(batch_id: str):
    """Audit export and write endpoints have been retired."""
    raise HTTPException(404, "Not found")


def _process_persistent_batch(batch_id: str):
    with db() as conn:
        batch = conn.execute("SELECT template_id FROM batches WHERE id = ?", (batch_id,)).fetchone()
        if not batch:
            return
        template_id = batch["template_id"]
        rows = conn.execute(
            "SELECT id, image_path FROM forms WHERE batch_id = ? AND status IN ('queued', 'processing') ORDER BY rowid",
            (batch_id,),
        ).fetchall()
    for row in rows:
        try:
            with db() as conn:
                conn.execute("UPDATE forms SET status = 'processing' WHERE id = ?", (row["id"],))
            _extract_fields(row["id"], batch_id, Path(row["image_path"]), template_id)
            with db() as conn:
                current = conn.execute("SELECT quality FROM forms WHERE id = ?", (row["id"],)).fetchone()
                if not current:
                    continue  # deleted while it was being read
                quality_ok = json.loads(current["quality"]).get("ok", False)
                conn.execute(
                    "UPDATE forms SET status = ? WHERE id = ?",
                    ("ready" if quality_ok else "quality_warning", row["id"]),
                )
                conn.execute("UPDATE batches SET processed_forms = processed_forms + 1 WHERE id = ?", (batch_id,))
        except Exception:
            logger.exception("Extraction failed for a form")
            with db() as conn:
                changed = conn.execute("UPDATE forms SET status = 'error' WHERE id = ?", (row["id"],)).rowcount
                conn.execute(
                    "UPDATE batches SET processed_forms = processed_forms + ? WHERE id = ?", (changed, batch_id)
                )
    with db() as conn:
        conn.execute("UPDATE batches SET status = 'review' WHERE id = ?", (batch_id,))
        any_fields = conn.execute(
            "SELECT 1 FROM fields JOIN forms ON forms.id = fields.form_id WHERE forms.batch_id = ?", (batch_id,)
        ).fetchone()
    if any_fields:
        _maybe_delete_after_review(batch_id)


def _process_volatile_batch(batch_id: str):
    with _volatile_lock:
        batch = VOLATILE.get(batch_id)
        if not batch:
            return
        form_refs = [(form["id"], form) for form in batch["forms"]]
        template_id = batch["template_id"]
    for form_id, form in form_refs:
        try:
            with _volatile_lock:
                raw = VOLATILE_IMAGES.get(form_id)
            image = Image.open(io.BytesIO(raw)).convert("RGB") if raw else None
            if image:
                aligned = align_to_template(image, template_id)
                image = aligned.image if aligned.ok else None
                _record_alignment(form["quality"], aligned, template_id)
            fields = extract_fields(form_id, template_id, image)
            form["fields"] = fields
            form["status"] = "ready" if form["quality"].get("ok") else "quality_warning"
        except Exception:
            logger.exception("Extraction failed for a form")
            form["status"] = "error"
            form["fields"] = []
        with _volatile_lock:
            current = VOLATILE.get(batch_id)
            if current:
                current["processed_forms"] += 1
    with _volatile_lock:
        batch = VOLATILE.get(batch_id)
        if batch:
            batch["status"] = "review"


@app.get("/api/batches/{batch_id}/layout-match")
def match_layout(batch_id: str):
    """Find the layout a page does fit, for a batch uploaded under the wrong one."""
    with db() as conn:
        batch = conn.execute("SELECT template_id FROM batches WHERE id = ? AND status = 'review'", (batch_id,)).fetchone()
        rows = conn.execute("SELECT image_path, quality FROM forms WHERE batch_id = ? ORDER BY rowid", (batch_id,)).fetchall()
    if not batch:
        raise HTTPException(404, "Batch not found")
    path = next(
        (
            Path(row["image_path"])
            for row in rows
            if row["image_path"] and json.loads(row["quality"]).get("alignment", {}).get("ok") is False
        ),
        None,
    )
    if path is None or not path.exists():
        return {"template_id": None}
    with Image.open(path) as source:
        image = source.convert("RGB")
    # A person's own layouts first: they made them because they use them.
    for template_id in [*(layout.template_id for layout in layouts.custom()), *layouts.TEMPLATES]:
        if template_id != batch["template_id"] and align_to_template(image, template_id).ok:
            return {"template_id": template_id}
    return {"template_id": None}


@app.post("/api/batches/{batch_id}/layout")
def change_layout(batch_id: str, choice: LayoutChoice, background_tasks: BackgroundTasks):
    """Read a batch again with another layout. Refused once anyone has reviewed a field."""
    title = template_json(choice.template_id)["title"]
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        batch = conn.execute("SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone()
        if not batch:
            raise HTTPException(404, "Batch not found")
        if batch["status"] != "review":
            raise HTTPException(409, "Tally is still reading this batch. Try again when it finishes.")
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
            quality = json.loads(form["quality"])
            note = quality.pop("alignment", {}).get("note")
            quality["issues"] = [issue for issue in quality.get("issues", []) if issue != note and not issue.startswith(CUT_OFF)]
            quality["ok"] = not quality["issues"]
            conn.execute("UPDATE forms SET quality = ?, status = 'queued' WHERE id = ?", (json.dumps(quality), form["id"]))
        old = layouts.find(batch["template_id"])
        name = title if old and batch["name"] == old.title else batch["name"]
        conn.execute(
            "UPDATE batches SET template_id = ?, name = ?, status = 'processing', processed_forms = 0, last_field_id = NULL WHERE id = ?",
            (choice.template_id, name, batch_id),
        )
    background_tasks.add_task(_process_persistent_batch, batch_id)
    return batch_detail(batch_id)


def _resume_processing_batches():
    with db() as conn:
        batch_ids = [row["id"] for row in conn.execute("SELECT id FROM batches WHERE status = 'processing'").fetchall()]
    for batch_id in batch_ids:
        _process_persistent_batch(batch_id)


def _field(row):
    image_url = f"/api/forms/{row['form_id']}/image" if "image_path" not in row.keys() or row["image_path"] else None
    context_url = f"/api/forms/{row['form_id']}/fields/{row['field_id']}/context" if image_url else None
    return {
        "id": row["id"],
        "field_id": row["field_id"],
        "label": row["label"],
        "type": row["field_type"],
        "bbox": json.loads(row["bbox"]),
        "value": dec(row["extracted_enc"]),
        "normalized": dec(row["normalized"]),
        "confidence": row["confidence"],
        "flagged": bool(row["flagged"]),
        "tier": row["tier"],
        "status": row["status"],
        "reviewed_at": row["reviewed_at"],
        "image_url": image_url,
        "context_url": context_url,
    }


def batch_detail(batch_id: str):
    if batch_id in VOLATILE:
        return volatile_detail(batch_id)
    with db() as conn:
        batch = conn.execute("SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone()
        if not batch:
            raise HTTPException(404, "Batch not found")
        forms = conn.execute("SELECT * FROM forms WHERE batch_id = ? ORDER BY rowid", (batch_id,)).fetchall()
        fields = conn.execute(
            "SELECT fields.*, forms.image_path FROM fields JOIN forms ON forms.id = fields.form_id WHERE forms.batch_id = ? ORDER BY fields.rowid",
            (batch_id,),
        ).fetchall()
    by_form = {}
    for form in forms:
        by_form[form["id"]] = {
            "id": form["id"],
            "filename": form["filename"],
            "quality": json.loads(form["quality"]),
            "status": form["status"],
            "fields": [],
        }
    for row in fields:
        by_form[row["form_id"]]["fields"].append(_field(row))
    pending = sum(
        1
        for row in fields
        if row["status"] == "pending"
    )
    cleanup_warning = None
    if batch["retention"] == "delete_after_review" and batch["status"] == "review" and forms and pending == 0:
        still_present = any(form["image_path"] and Path(form["image_path"]).exists() for form in forms)
        if still_present or (UPLOAD_DIR / batch_id).exists():
            cleanup_warning = "Source scans could not be removed automatically; check folder permissions or delete the batch to retry."
    detail = {
        "id": batch["id"],
        "created_at": batch["created_at"],
        "name": batch["name"],
        "template_id": batch["template_id"],
        "retention": batch["retention"],
        "status": batch["status"],
        "total_forms": batch["total_forms"],
        "processed_forms": batch["processed_forms"],
        "field_count": len(fields),
        "pending_review": pending,
        "last_field_id": batch["last_field_id"],
        "engine_note": engine_note(),
        "people_rows": any(has_people_rows(form) for form in by_form.values()),
        "whole_names": any(has_whole_names(form) for form in by_form.values()),
        "people_count": people_count(list(by_form.values())) if not pending else None,
        "forms": list(by_form.values()),
    }
    if cleanup_warning:
        detail["cleanup_warning"] = cleanup_warning
    return detail


def volatile_detail(batch_id: str):
    with _volatile_lock:
        batch = VOLATILE.get(batch_id)
    if not batch:
        raise HTTPException(404, "Batch not found")
    fields = [f for form in batch["forms"] for f in form["fields"]]
    pending = sum(1 for f in fields if f["status"] == "pending")
    people = [
        {**form, "fields": [{**field, "value": field.get("extracted", "")} for field in form["fields"]]} for form in batch["forms"]
    ]
    return {
        **{k: v for k, v in batch.items() if k != "forms"},
        "engine_note": engine_note(),
        "field_count": len(fields),
        "pending_review": pending,
        "people_rows": any(has_people_rows(form) for form in people),
        "whole_names": any(has_whole_names(form) for form in people),
        "people_count": people_count(people) if not pending else None,
        "forms": [
            {
                **form,
                "fields": [
                    {
                        **field,
                        "value": field.get("extracted", ""),
                        "type": field.get("field_type"),
                        "image_url": f"/api/forms/{form['id']}/image",
                        "context_url": f"/api/forms/{form['id']}/fields/{field['field_id']}/context",
                    }
                    for field in form["fields"]
                ],
            }
            for form in batch["forms"]
        ],
    }


@app.post("/api/batches/{batch_id}/cursor")
def update_cursor(batch_id: str, cursor: CursorRequest):
    """Persist current review field so a closed tab resumes at the same place."""
    if batch_id in VOLATILE:
        with _volatile_lock:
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
    with db() as conn:
        rows = conn.execute("SELECT * FROM batches ORDER BY created_at DESC").fetchall()
    with _volatile_lock:
        volatile = list(VOLATILE.values())
    return [
        {
            "id": row["id"],
            "created_at": row["created_at"],
            "name": row["name"],
            "template_id": row["template_id"],
            "status": row["status"],
            "total_forms": row["total_forms"],
            "processed_forms": row["processed_forms"],
            "retention": row["retention"],
        }
        for row in rows
    ] + [
        {
            k: b[k]
            for k in (
                "id",
                "created_at",
                "name",
                "template_id",
                "status",
                "total_forms",
                "processed_forms",
                "retention",
            )
        }
        for b in volatile
    ]


@app.get("/api/batches/{batch_id}")
def get_batch(batch_id: str):
    return batch_detail(batch_id)


@app.get("/api/forms/{form_id}/image")
def form_image(form_id: str):
    with _volatile_lock:
        volatile_image = VOLATILE_IMAGES.get(form_id)
    if volatile_image is not None:
        with _volatile_lock:
            media_type = VOLATILE_IMAGE_TYPES.get(form_id, "application/octet-stream")
        return Response(content=volatile_image, media_type=media_type, headers={"Cache-Control": "no-store"})
    with db() as conn:
        row = conn.execute("SELECT image_path FROM forms WHERE id = ?", (form_id,)).fetchone()
    if not row or not row["image_path"] or not Path(row["image_path"]).exists():
        raise HTTPException(404, "Image not retained; no-retention mode was used")
    return FileResponse(row["image_path"])


def _form_image_source(form_id: str):
    with _volatile_lock:
        raw = VOLATILE_IMAGES.get(form_id)
    if raw is not None:
        return raw
    with db() as conn:
        row = conn.execute("SELECT image_path FROM forms WHERE id = ?", (form_id,)).fetchone()
    if not row or not row["image_path"] or not Path(row["image_path"]).exists():
        raise HTTPException(404, "Image not retained; no-retention mode was used or review is complete")
    return Path(row["image_path"]).read_bytes()


@app.get("/api/forms/{form_id}/fields/{field_id}/context")
def field_context(form_id: str, field_id: str, tight: bool = False):
    with _volatile_lock:
        volatile_field = next(
            (
                field
                for batch in VOLATILE.values()
                for form in batch["forms"]
                if form["id"] == form_id
                for field in form["fields"]
                if field["field_id"] == field_id
            ),
            None,
        )
        volatile_template = next(
            (batch["template_id"] for batch in VOLATILE.values() for form in batch["forms"] if form["id"] == form_id),
            None,
        )
    if volatile_field:
        bbox = volatile_field["bbox"]
        template_id = volatile_template
        with _volatile_lock:
            quality = next(
                (form["quality"] for batch in VOLATILE.values() for form in batch["forms"] if form["id"] == form_id), {}
            )
    else:
        with db() as conn:
            row = conn.execute(
                """SELECT fields.bbox, forms.quality, batches.template_id FROM fields
                JOIN forms ON forms.id = fields.form_id JOIN batches ON batches.id = forms.batch_id
                WHERE forms.id = ? AND fields.field_id = ?""",
                (form_id, field_id),
            ).fetchone()
        if not row:
            raise HTTPException(404, "Field not found")
        bbox, template_id = json.loads(row["bbox"]), row["template_id"]
        quality = json.loads(row["quality"])
    template = layouts.find(template_id)
    try:
        image = Image.open(io.BytesIO(_form_image_source(form_id))).convert("RGB")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "Image cannot be read") from exc
    if template is None:  # its folder was removed by hand; show the whole page
        quality = {"alignment": {"ok": False}}
    # Use the same warp as extraction so this is the crop OCR actually saw.
    alignment = quality.get("alignment", {})
    if alignment.get("matrix") and template is not None:
        image = warp_to_template(image, template_id, alignment["matrix"], rotation=alignment.get("rotation", 0))
    else:
        # Old batches dont have a saved warp, and some pages didnt line up.
        aligned = None if alignment.get("ok") is False else align_to_template(image, template_id)
        if aligned is None or not aligned.ok:
            image.thumbnail((1000, 1400))
            output = io.BytesIO()
            image.save(output, format="PNG")
            return Response(content=output.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"})
        image = aligned.image
    x, y, w, h = bbox
    sx, sy = image.width / template.image_size[0], image.height / template.image_size[1]
    left = int(x * sx)
    top = int(y * sy)
    right = int((x + w) * sx)
    bottom = int((y + h) * sy)
    # Show enough around the field to read it, including the label and next row.
    pad_x = max(int(h * sx * 1.2), int(image.width * 0.035))
    pad_y = max(int(h * sy * 1.5), int(image.height * 0.018))
    if tight:  # the field alone, for checking several at once
        pad_x, pad_y = int(h * sy * 0.15), int(h * sy * 0.04)
    crop = image.crop(
        (max(0, left - pad_x), max(0, top - pad_y), min(image.width, right + pad_x), min(image.height, bottom + pad_y))
    )
    if tight:
        crop = trim_blank_right(crop)
    output = io.BytesIO()
    crop.save(output, format="PNG")
    return Response(content=output.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"})


def _active_lock(field_pk: str):
    with _volatile_lock:
        volatile = VOLATILE_LOCKS.get(field_pk)
        if volatile and volatile["expires_at"] <= time.time():
            VOLATILE_LOCKS.pop(field_pk, None)
            volatile = None
        if volatile:
            return volatile
    with db() as conn:
        row = conn.execute("SELECT * FROM field_locks WHERE field_id = ?", (field_pk,)).fetchone()
        if row and row["expires_at"] <= time.time():
            conn.execute("DELETE FROM field_locks WHERE field_id = ?", (field_pk,))
            return None
        return row


@app.post("/api/fields/{field_pk}/lock")
def lock_field(field_pk: str, request: LockRequest, x_tally_lock_token: str | None = Header(default=None)):
    token = x_tally_lock_token or secrets.token_urlsafe(24)
    expires_at = time.time() + 300
    with _volatile_lock:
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
    with _volatile_lock:
        volatile_lock = VOLATILE_LOCKS.get(field_pk)
        if volatile_lock:
            if not x_tally_lock_token or volatile_lock["token"] != x_tally_lock_token:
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
    decision: Decision,
    x_tally_lock_token: str | None = Header(default=None),
    x_tally_reviewer: str = Header(default="local-user"),
):
    if decision.action == "correct" and decision.value is None:
        raise HTTPException(400, "Corrected value required")
    with _volatile_lock:
        for batch in VOLATILE.values():
            for form in batch["forms"]:
                field = next((f for f in form["fields"] if f["id"] == field_pk), None)
                if field:
                    lock = VOLATILE_LOCKS.get(field_pk)
                    if not lock or lock["expires_at"] <= time.time() or lock["token"] != x_tally_lock_token:
                        if lock and lock["expires_at"] <= time.time():
                            VOLATILE_LOCKS.pop(field_pk, None)
                        raise HTTPException(409, "Review lock expired or missing; reopen this field")
                    if x_tally_reviewer != lock["reviewer"]:
                        raise HTTPException(409, "Reviewer does not own this field lock")
                    history = VOLATILE_HISTORY.setdefault(field_pk, [])
                    if decision.action == "undo":
                        if history:
                            previous = history.pop()
                            field.update(previous)
                        VOLATILE_LOCKS.pop(field_pk, None)
                        return {"ok": True, "field_id": field_pk, "status": field["status"]}
                    history.append({key: field[key] for key in ("extracted", "normalized", "status", "reviewed_at")})
                    if decision.action == "correct":
                        field["extracted"] = decision.value
                        field["normalized"] = normalize_value(decision.value, field["field_type"])
                    elif decision.action in {"blank", "illegible"}:
                        field["extracted"] = ""
                        field["normalized"] = ""
                    field["status"] = decision.action
                    field["reviewed_at"] = now()
                    VOLATILE_LOCKS.pop(field_pk, None)
                    return {"ok": True, "field_id": field_pk, "status": field["status"]}
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM fields WHERE id = ?", (field_pk,)).fetchone()
        if not row:
            raise HTTPException(404, "Field not found")
        lock = conn.execute("SELECT * FROM field_locks WHERE field_id = ?", (field_pk,)).fetchone()
        if not lock or lock["expires_at"] <= time.time() or lock["token"] != x_tally_lock_token:
            if lock and lock["expires_at"] <= time.time():
                conn.execute("DELETE FROM field_locks WHERE field_id = ?", (field_pk,))
            raise HTTPException(409, "Review lock expired or missing; reopen this field")
        if x_tally_reviewer != lock["reviewer"]:
            raise HTTPException(409, "Reviewer does not own this field lock")
        batch_id = conn.execute("SELECT batch_id FROM forms WHERE id = ?", (row["form_id"],)).fetchone()["batch_id"]
        dec(row["extracted_enc"])
        dec(row["normalized"])
        if decision.action == "undo":
            previous = conn.execute(
                "SELECT * FROM field_history WHERE field_id = ? ORDER BY id DESC LIMIT 1", (field_pk,)
            ).fetchone()
            if previous:
                dec(previous["extracted_enc"])
                dec(previous["normalized"])
                conn.execute(
                    """UPDATE fields SET extracted_enc = ?, normalized = ?, status = ?, reviewed_at = ? WHERE id = ?""",
                    (
                        previous["extracted_enc"],
                        previous["normalized"],
                        previous["status"],
                        previous["reviewed_at"],
                        field_pk,
                    ),
                )
                conn.execute("DELETE FROM field_history WHERE id = ?", (previous["id"],))
        else:
            status = decision.action
            conn.execute(
                """INSERT INTO field_history (field_id, extracted_enc, normalized, status, reviewed_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?)""",
                (field_pk, row["extracted_enc"], row["normalized"], row["status"], row["reviewed_at"], now()),
            )
            if decision.action == "correct":
                normalized = normalize_value(decision.value, row["field_type"])
                conn.execute(
                    "UPDATE fields SET extracted_enc = ?, normalized = ? WHERE id = ?",
                    (enc(decision.value, conn=conn), enc(normalized, conn=conn), field_pk),
                )
            elif decision.action in {"blank", "illegible"}:
                conn.execute("UPDATE fields SET extracted_enc = '', normalized = '' WHERE id = ?", (field_pk,))
            conn.execute("UPDATE fields SET status = ?, reviewed_at = ? WHERE id = ?", (status, now(), field_pk))
        reviewed = conn.execute(
            "SELECT COUNT(*) AS n FROM fields WHERE form_id IN (SELECT id FROM forms WHERE batch_id = ?) AND status IN ('confirm', 'correct', 'blank', 'illegible')",
            (batch_id,),
        ).fetchone()["n"]
        conn.execute("UPDATE batches SET reviewed_fields = ? WHERE id = ?", (reviewed, batch_id))
        result_status = conn.execute("SELECT status FROM fields WHERE id = ?", (field_pk,)).fetchone()["status"]
        conn.execute("DELETE FROM field_locks WHERE field_id = ?", (field_pk,))
    cleanup_warning = _maybe_delete_after_review(batch_id)
    response: dict[str, Any] = {"ok": True, "field_id": field_pk, "status": result_status}
    if cleanup_warning:
        response["cleanup_warning"] = cleanup_warning
    return response


class ConfirmRequest(BaseModel):
    field_ids: list[str] = Field(min_length=1, max_length=2000)


def _glance_status(text: str) -> str:
    """The decision a quick check records: blank fields are blank, the rest confirmed."""
    return "confirm" if text else "blank"


@app.post("/api/batches/{batch_id}/confirm")
def confirm_glanced(batch_id: str, request: ConfirmRequest):
    """Record a person's quick check of several high-confidence readings at once.

    Only pending fields in the glance tier qualify, and each one was shown beside
    its handwriting. Fields another tab is editing are left for it.
    """
    wanted, done = set(request.field_ids), []
    stamp = now()
    with _volatile_lock:
        batch = VOLATILE.get(batch_id)
        if batch:
            for form in batch["forms"]:
                for field in form["fields"]:
                    if field["id"] not in wanted or field["status"] != "pending" or field.get("tier") != "glance":
                        continue
                    lock = VOLATILE_LOCKS.get(field["id"])
                    if lock and lock["expires_at"] > time.time() and lock["reviewer"] != "local-user":
                        continue
                    VOLATILE_HISTORY.setdefault(field["id"], []).append(
                        {key: field[key] for key in ("extracted", "normalized", "status", "reviewed_at")}
                    )
                    VOLATILE_LOCKS.pop(field["id"], None)
                    field["status"] = _glance_status(field["extracted"])
                    field["reviewed_at"] = stamp
                    done.append(field["id"])
            return {"ok": True, "confirmed": done}
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute("SELECT 1 FROM batches WHERE id = ?", (batch_id,)).fetchone():
            raise HTTPException(404, "Batch not found")
        rows = conn.execute(
            """SELECT fields.*, field_locks.reviewer AS lock_reviewer, field_locks.expires_at AS lock_expires
            FROM fields JOIN forms ON forms.id = fields.form_id
            LEFT JOIN field_locks ON field_locks.field_id = fields.id
            WHERE forms.batch_id = ? AND fields.status = 'pending' AND fields.tier = 'glance'""",
            (batch_id,),
        ).fetchall()
        for row in rows:
            if row["id"] not in wanted:
                continue
            if row["lock_expires"] and row["lock_expires"] > time.time() and row["lock_reviewer"] != "local-user":
                continue
            extracted_value = dec(row["extracted_enc"])
            dec(row["normalized"])
            conn.execute(
                """INSERT INTO field_history (field_id, extracted_enc, normalized, status, reviewed_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?)""",
                (row["id"], row["extracted_enc"], row["normalized"], row["status"], row["reviewed_at"], stamp),
            )
            conn.execute(
                "UPDATE fields SET status = ?, reviewed_at = ? WHERE id = ?",
                (_glance_status(extracted_value), stamp, row["id"]),
            )
            conn.execute("DELETE FROM field_locks WHERE field_id = ?", (row["id"],))
            done.append(row["id"])
        conn.execute("UPDATE batches SET reviewed_fields = reviewed_fields + ? WHERE id = ?", (len(done), batch_id))
    cleanup_warning = _maybe_delete_after_review(batch_id)
    response: dict[str, Any] = {"ok": True, "confirmed": done}
    if cleanup_warning:
        response["cleanup_warning"] = cleanup_warning
    return response


def _remove_batch_files(batch_id: str, form_paths: list[tuple[str, str]]) -> tuple[list[str], list[str]]:
    """Unlink retained form images and remove the batch upload folder, tracking failures."""
    removed_form_ids: list[str] = []
    failed_paths: list[str] = []
    for form_id, image_path in form_paths:
        path = Path(image_path)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        if path.exists():
            failed_paths.append(str(path))
        else:
            removed_form_ids.append(form_id)
    batch_dir = UPLOAD_DIR / batch_id
    if batch_dir.exists() and not failed_paths:
        try:
            shutil.rmtree(batch_dir)
        except OSError:
            pass
    if batch_dir.exists() and str(batch_dir) not in failed_paths:
        failed_paths.append(str(batch_dir))
    return removed_form_ids, failed_paths


def _maybe_delete_after_review(batch_id: str) -> str | None:
    with db() as conn:
        batch = conn.execute("SELECT retention, status FROM batches WHERE id = ?", (batch_id,)).fetchone()
        # Later forms have no fields yet while OCR runs, but we still need their scans.
        if not batch or batch["retention"] != "delete_after_review" or batch["status"] != "review":
            return None
        if not conn.execute("SELECT 1 FROM forms WHERE batch_id = ?", (batch_id,)).fetchone():
            return None
        pending = conn.execute(
            "SELECT COUNT(*) AS n FROM fields WHERE form_id IN (SELECT id FROM forms WHERE batch_id = ?) AND status = 'pending'",
            (batch_id,),
        ).fetchone()["n"]
        if pending != 0:
            return None
        rows = conn.execute(
            "SELECT id, image_path FROM forms WHERE batch_id = ? AND image_path IS NOT NULL", (batch_id,)
        ).fetchall()
    removed_ids, failed = _remove_batch_files(batch_id, [(row["id"], row["image_path"]) for row in rows])
    if removed_ids:
        with db() as conn:
            placeholders = ",".join("?" for _ in removed_ids)
            conn.execute(f"UPDATE forms SET image_path = NULL WHERE id IN ({placeholders})", removed_ids)
    if failed:
        logger.warning("Automatic post-review cleanup left %s behind for batch %s", ", ".join(failed), batch_id)
        return "Source scans could not be removed automatically; check folder permissions or delete the batch to retry."
    return None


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
    with _volatile_lock:
        batch = VOLATILE.get(batch_id)
        if batch:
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
    removed_form_ids, failed_paths = _remove_batch_files(
        batch_id, [(item["id"], item["image_path"]) for item in form_rows]
    )
    if removed_form_ids and failed_paths:
        with db() as conn:
            placeholders = ",".join("?" for _ in removed_form_ids)
            conn.execute(f"UPDATE forms SET image_path = NULL WHERE id IN ({placeholders})", removed_form_ids)
    batch_dir = UPLOAD_DIR / batch_id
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
            conn.execute("DELETE FROM workspace_meta WHERE key = ?", (_KEY_CHECK_NAME,))
    return {
        "ok": True,
        "deleted": batch_id,
        "deletion_receipt": {"deleted_at": deleted_at, "batch_id": batch_id, "images_removed": True},
    }


@app.delete("/api/forms/{form_id}")
def delete_form(form_id: str):
    deleted_at = now()
    with _volatile_lock:
        for batch_id, batch in VOLATILE.items():
            match = next((form for form in batch["forms"] if form["id"] == form_id), None)
            if match:
                field_ids = [field["id"] for field in match["fields"]]
                for field_id in field_ids:
                    VOLATILE_HISTORY.pop(field_id, None)
                    VOLATILE_LOCKS.pop(field_id, None)
                VOLATILE_IMAGES.pop(form_id, None)
                VOLATILE_IMAGE_TYPES.pop(form_id, None)
                batch["forms"].remove(match)
                batch["total_forms"] = len(batch["forms"])
                batch["processed_forms"] = min(batch["processed_forms"], batch["total_forms"])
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
        remaining = conn.execute("SELECT COUNT(*) AS n FROM forms WHERE batch_id = ?", (form_row["batch_id"],)).fetchone()[
            "n"
        ]
        processed = conn.execute(
            "SELECT COUNT(*) AS n FROM forms WHERE batch_id = ? AND status NOT IN ('queued', 'processing')",
            (form_row["batch_id"],),
        ).fetchone()["n"]
        conn.execute(
            "UPDATE batches SET total_forms = ?, processed_forms = ? WHERE id = ?",
            (remaining, processed, form_row["batch_id"]),
        )
    # If you delete the last unchecked form, the rest are done.
    cleanup_warning = _maybe_delete_after_review(form["batch_id"])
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
    if asset_path.startswith("_next/static/") and ".." not in Path(asset_path).parts and not asset_path.endswith(".map"):
        next_root = (FRONTEND / "_next" / "static").resolve()
        if candidate.is_relative_to(next_root) and candidate.is_file():
            return FileResponse(candidate)
    raise HTTPException(404, "Not found")
