"""What the pages are told about batches and forms, the same for saved and memory-only batches."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from backend import pages, storage
from backend.exporting import has_people_rows, has_whole_names, people_count
from backend.extraction import VISION, engines_ready
from backend.storage import VOLATILE, dec, volatile_form, volatile_lock
from eval import layouts

CLEANUP_WARNING = "Source scans could not be removed automatically; check folder permissions or delete the batch to retry."
FORM_NOT_FOUND = "This form is no longer here. It may have been deleted."


def engine_note():
    if not engines_ready():
        return "No local reader is ready. Values can still be typed during review."
    if not VISION.available:
        return "Apple Vision is unavailable. Check names and free text closely."
    return "Digits and text are read on this computer."


def _form(form: dict[str, Any], template_id: str, fields: list[dict[str, Any]], has_scan: bool) -> dict[str, Any]:
    template = layouts.find(template_id)
    aligned = pages.is_aligned(form["quality"], template_id)
    return {
        **{key: form[key] for key in ("id", "filename", "quality", "status")},
        "page_url": f"/api/forms/{form['id']}/page" if has_scan else None,
        "page_size": list(template.image_size) if template else [850, 1100],
        "aligned": aligned,
        "fields": fields,
    }


def _links(form_id: str, field_id: str, has_scan: bool) -> dict[str, str | None]:
    return {
        "image_url": f"/api/forms/{form_id}/image" if has_scan else None,
        "context_url": f"/api/forms/{form_id}/fields/{field_id}/context" if has_scan else None,
    }


def _saved_field(row, has_scan: bool, cipher) -> dict[str, Any]:
    return {
        "id": row["id"],
        "field_id": row["field_id"],
        "label": row["label"],
        "type": row["field_type"],
        "bbox": json.loads(row["bbox"]),
        "value": dec(row["extracted_enc"], cipher),
        "normalized": dec(row["normalized"], cipher),
        "options": json.loads(dec(row["options_enc"], cipher) or "[]"),
        "confidence": row["confidence"],
        "flagged": bool(row["flagged"]),
        "tier": row["tier"],
        "status": row["status"],
        "reviewed_at": row["reviewed_at"],
        **_links(row["form_id"], row["field_id"], has_scan),
    }


def _saved_form(row, template_id: str, field_rows, cipher) -> dict[str, Any]:
    has_scan = bool(row["image_path"])
    form = {"id": row["id"], "filename": row["filename"], "quality": json.loads(row["quality"]), "status": row["status"]}
    return _form(form, template_id, [_saved_field(field, has_scan, cipher) for field in field_rows], has_scan)


def _memory_form(form: dict[str, Any], template_id: str) -> dict[str, Any]:
    fields = [
        {
            **{key: value for key, value in field.items() if key != "reading"},
            "value": field["extracted"],
            "type": field["field_type"],
            "options": field.get("options", []),
            **_links(form["id"], field["field_id"], True),
        }
        for field in form["fields"]
    ]
    return _form(form, template_id, fields, True)


def form_detail(form_id: str) -> dict[str, Any]:
    with volatile_lock:
        found = volatile_form(form_id)
        if found:
            batch, form = found
            return {**_memory_form(form, batch["template_id"]), "batch_id": batch["id"]}
    with storage.db() as conn:
        row = conn.execute(
            "SELECT forms.*, batches.template_id FROM forms JOIN batches ON batches.id = forms.batch_id WHERE forms.id = ?",
            (form_id,),
        ).fetchone()
        if not row:
            raise HTTPException(404, FORM_NOT_FOUND)
        fields = conn.execute("SELECT * FROM fields WHERE form_id = ? ORDER BY rowid", (form_id,)).fetchall()
    return {**_saved_form(row, row["template_id"], fields, storage.open_cipher()), "batch_id": row["batch_id"]}


def _kinds(form: dict[str, Any]) -> dict[str, bool]:
    return {"people_rows": has_people_rows(form), "whole_names": has_whole_names(form)}


def _scans_left_behind(batch, forms, pending: int) -> bool:
    if batch["retention"] != "delete_after_review" or batch["status"] != "review" or not forms or pending:
        return False
    still_present = any(form["image_path"] and Path(form["image_path"]).exists() for form in forms)
    return still_present or (storage.UPLOAD_DIR / batch["id"]).exists()


LISTED = ("id", "created_at", "name", "template_id", "status", "total_forms", "processed_forms", "retention")


def batch_list() -> list[dict[str, Any]]:
    """Every batch, with how many of its forms have no answers left to check."""
    with storage.db() as conn:
        rows = conn.execute("SELECT * FROM batches ORDER BY created_at DESC").fetchall()
        checked = dict(
            conn.execute(
                """SELECT forms.batch_id, COUNT(*) FROM forms
                WHERE EXISTS (SELECT 1 FROM fields WHERE form_id = forms.id)
                    AND NOT EXISTS (SELECT 1 FROM fields WHERE form_id = forms.id AND status = 'pending')
                GROUP BY forms.batch_id"""
            ).fetchall()
        )
    saved = [{**{key: row[key] for key in LISTED}, "checked_forms": checked.get(row["id"], 0)} for row in rows]
    with volatile_lock:
        memory = [
            {
                **{key: batch[key] for key in LISTED},
                "checked_forms": sum(
                    bool(form["fields"]) and all(field["status"] != "pending" for field in form["fields"]) for form in batch["forms"]
                ),
            }
            for batch in VOLATILE.values()
        ]
    return saved + memory


def progress(batch_id: str) -> dict[str, Any]:
    """The state of a batch and its forms, without reading any answers unless review is finished."""
    with volatile_lock:
        batch = VOLATILE.get(batch_id)
        if batch:
            return _memory_progress(batch)
    with storage.db() as conn:
        return _saved_progress(conn, batch_id)


def _saved_progress(conn, batch_id: str) -> dict[str, Any]:
    batch = conn.execute("SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone()
    if not batch:
        raise HTTPException(404, "Batch not found")
    forms = conn.execute(
        """SELECT forms.id, forms.filename, forms.status, forms.image_path, COUNT(fields.id) AS field_count,
            COALESCE(SUM(fields.status = 'pending'), 0) AS pending
        FROM forms LEFT JOIN fields ON fields.form_id = forms.id
        WHERE forms.batch_id = ? GROUP BY forms.id ORDER BY forms.rowid""",
        (batch_id,),
    ).fetchall()
    read = next((form["id"] for form in forms if form["field_count"]), None)
    # Every form in a batch has the same layout, so one form's labels say what kind it is.
    labels = conn.execute("SELECT label, field_type FROM fields WHERE form_id = ? ORDER BY rowid", (read,)).fetchall()
    kinds = _kinds({"fields": [dict(row) for row in labels]})
    pending = sum(form["pending"] for form in forms)
    people = None
    if batch["status"] == "review" and not pending:
        people = _count_saved_people(conn, batch_id) if kinds["people_rows"] else 0
    result = {
        **{key: batch[key] for key in ("id", "status", "total_forms", "processed_forms")},
        "field_count": sum(form["field_count"] for form in forms),
        "pending_review": pending,
        **kinds,
        "people_count": people,
        "forms": [{key: form[key] for key in ("id", "filename", "status", "field_count", "pending")} for form in forms],
    }
    if _scans_left_behind(batch, forms, pending):
        result["cleanup_warning"] = CLEANUP_WARNING
    return result


def _count_saved_people(conn, batch_id: str) -> int:
    rows = conn.execute(
        """SELECT fields.form_id, fields.field_id, fields.label, fields.status, fields.extracted_enc
        FROM fields JOIN forms ON forms.id = fields.form_id WHERE forms.batch_id = ? ORDER BY fields.rowid""",
        (batch_id,),
    ).fetchall()
    cipher, forms = storage.open_cipher(), {}
    for row in rows:
        form = forms.setdefault(row["form_id"], {"id": row["form_id"], "fields": []})
        form["fields"].append({**dict(row), "value": dec(row["extracted_enc"], cipher)})
    return people_count(list(forms.values()))


def _memory_progress(batch: dict[str, Any]) -> dict[str, Any]:
    forms = [
        {
            **{key: form[key] for key in ("id", "filename", "status")},
            "field_count": len(form["fields"]),
            "pending": sum(field["status"] == "pending" for field in form["fields"]),
        }
        for form in batch["forms"]
    ]
    pending = sum(form["pending"] for form in forms)
    read = [
        {**form, "fields": [{**field, "value": field["extracted"]} for field in form["fields"]]} for form in batch["forms"]
    ]
    done = batch["status"] == "review" and not pending
    return {
        **{key: batch[key] for key in ("id", "status", "total_forms", "processed_forms")},
        "field_count": sum(form["field_count"] for form in forms),
        "pending_review": pending,
        "people_rows": any(has_people_rows(form) for form in read),
        "whole_names": any(has_whole_names(form) for form in read),
        "people_count": people_count(read) if done else None,
        "forms": forms,
    }


def batch_brief(batch_id: str) -> dict[str, Any]:
    return {key: value for key, value in progress(batch_id).items() if key != "forms"}


def _detail(batch, brief: dict[str, Any], repeats: dict[str, str], forms: list[dict[str, Any]]) -> dict[str, Any]:
    kept = ("id", "created_at", "name", "template_id", "retention", "status", "last_field_id")
    brief = {key: value for key, value in brief.items() if key != "forms"}
    return {**{key: batch[key] for key in kept}, **brief, "engine_note": engine_note(), "repeats": repeats, "forms": forms}


def batch_detail(batch_id: str) -> dict[str, Any]:
    with volatile_lock:
        batch = VOLATILE.get(batch_id)
        if batch:
            forms = [_memory_form(form, batch["template_id"]) for form in batch["forms"]]
            return _detail(batch, _memory_progress(batch), dict(batch.get("repeats", {})), forms)
    with storage.db() as conn:
        conn.execute("BEGIN")  # one moment in time, even if a form finishes meanwhile
        brief = _saved_progress(conn, batch_id)
        batch = conn.execute("SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone()
        forms = conn.execute("SELECT * FROM forms WHERE batch_id = ? ORDER BY rowid", (batch_id,)).fetchall()
        fields = conn.execute(
            "SELECT fields.* FROM fields JOIN forms ON forms.id = fields.form_id WHERE forms.batch_id = ? ORDER BY fields.rowid",
            (batch_id,),
        ).fetchall()
    cipher, by_form = storage.open_cipher(), {}
    for row in fields:
        by_form.setdefault(row["form_id"], []).append(row)
    shown = [_saved_form(form, batch["template_id"], by_form.get(form["id"], []), cipher) for form in forms]
    return _detail(batch, brief, json.loads(dec(batch["repeats_enc"], cipher) or "{}"), shown)
