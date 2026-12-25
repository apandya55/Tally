"""Reading pages in the background, a few at a time, while people review the ones already read."""

from __future__ import annotations

import copy
import io
import json
import logging
import os
import threading
from collections import Counter, deque
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from PIL import Image

from backend import pages, storage
from backend.extraction import extract_fields
from backend.imaging import CROP_GUESS
from backend.saving import other_readings, with_repeat
from backend.storage import (
    VOLATILE,
    VOLATILE_IMAGES,
    count_progress,
    count_volatile_progress,
    dec,
    delete_scans_if_reviewed,
    enc,
    volatile_form,
    volatile_lock,
)
from eval import layouts
from eval.alignment import align_to_template, fields_outside
from eval.identify import identify

logger = logging.getLogger("tally")

# Leave room for the browser and for the server's own requests.
READERS = min(3, max(1, (os.cpu_count() or 2) // 2))
_slots = threading.Semaphore(READERS)  # shared, so two uploads do not double the load

CUT_OFF = "part of the form is outside the picture"
UNMATCHED = "this page did not match any of your forms; type its answers from the picture, or delete it from this batch"


def in_order(jobs: Iterable[Any], work: Callable[[Any], None]) -> None:
    """Run the jobs a few at a time, starting them in order. Returns when all are done.

    The threads are daemons so that closing Tally does not wait for a long stack.
    """
    waiting = deque(jobs)

    def run():
        while True:
            with _slots:
                try:
                    job = waiting.popleft()
                except IndexError:
                    return
                try:
                    work(job)
                except Exception:
                    logger.exception("A page could not be handled")

    threads = [threading.Thread(target=run, name="tally-reader", daemon=True) for _ in range(min(READERS, len(waiting)))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def record_alignment(quality: dict[str, Any], aligned, template_id: str) -> None:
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
        issues = [issue for issue in issues if issue not in {CROP_GUESS, UNMATCHED}]
        missing = fields_outside(template_id, aligned.matrix)
        if missing:
            named = ", ".join(missing[:3]) + (f" and {len(missing) - 3} more" if len(missing) > 3 else "")
            issues.append(f"{CUT_OFF} ({named}). Retake it with all four corners showing")
    elif UNMATCHED not in issues:
        issues = [*issues, aligned.note]
    quality["issues"] = issues
    quality["ok"] = not issues


def forget_layout(quality: dict[str, Any]) -> dict[str, Any]:
    """A page's quality without anything that was only true for the layout it was read with."""
    note = quality.pop("alignment", {}).get("note")
    issues = [issue for issue in quality.get("issues", []) if issue not in {note, UNMATCHED} and not issue.startswith(CUT_OFF)]
    return {**quality, "issues": issues, "ok": not issues}


def _read_page(form_id: str, template_id: str, raw: bytes | None, quality: dict[str, Any]):
    """Line the page up, prepare its picture for review and read its fields."""
    quality, image = copy.deepcopy(quality), None
    if raw:
        try:
            image = Image.open(io.BytesIO(raw)).convert("RGB")
        except Exception:
            image = None
    if image:
        aligned = align_to_template(image, template_id)
        record_alignment(quality, aligned, template_id)
        try:
            pages.PAGES.put(form_id, pages.version(quality, template_id), pages.encode(aligned.image), ahead=True)
        except Exception:  # it is made again when someone opens the form
            logger.exception("A page picture could not be prepared")
        image = aligned.image if aligned.ok else None
    fields = extract_fields(form_id, template_id, image)
    for field in fields:
        field["options"] = other_readings(field["extracted"], field.get("options", []))
    return quality, fields


def _apply_repeats(fields: list[dict[str, Any]], repeats: dict[str, str], quality: dict[str, Any]) -> list[dict[str, Any]]:
    aligned = bool(quality.get("alignment", {}).get("ok"))
    return [
        with_repeat(field, repeats[field["field_id"]], aligned) if field["field_id"] in repeats else {**field, "reading": None}
        for field in fields
    ]


def read_saved_batch(batch_id: str) -> None:
    with storage.db() as conn:
        rows = conn.execute(
            "SELECT id FROM forms WHERE batch_id = ? AND status = 'queued' ORDER BY rowid", (batch_id,)
        ).fetchall()
    in_order([row["id"] for row in rows], _read_saved_form)
    # Normally the last form has done this already. A batch that lost all its forms has no last form.
    with storage.db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        count_progress(conn, batch_id)


def _read_saved_form(form_id: str) -> None:
    with storage.db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        form = conn.execute(
            """SELECT forms.image_path, forms.quality, forms.batch_id, batches.template_id
            FROM forms JOIN batches ON batches.id = forms.batch_id WHERE forms.id = ? AND forms.status = 'queued'""",
            (form_id,),
        ).fetchone()
        if not form:  # deleted, or already being read
            return
        conn.execute("UPDATE forms SET status = 'processing' WHERE id = ?", (form_id,))
    template_id = form["template_id"]
    # Reading takes a while. Nothing is held open during it, so people can save meanwhile.
    try:
        path = Path(form["image_path"]) if form["image_path"] else None
        raw = path.read_bytes() if path and path.exists() else None
        quality, fields = _read_page(form_id, template_id, raw, json.loads(form["quality"]))
        finished = _store_reading(form_id, template_id, quality, fields)
    except Exception:
        logger.exception("Extraction failed for a form")
        finished = _store_reading(form_id, template_id, None, [])
    if finished:
        delete_scans_if_reviewed(form["batch_id"])


def _store_reading(form_id: str, template_id: str, quality: dict[str, Any] | None, fields: list[dict[str, Any]]) -> bool:
    """Save what was read, or an error when quality is None. True once the whole batch is read."""
    with storage.db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute(
            """SELECT forms.status, forms.batch_id, batches.template_id, batches.repeats_enc
            FROM forms JOIN batches ON batches.id = forms.batch_id WHERE forms.id = ?""",
            (form_id,),
        ).fetchone()
        # Deleted, or sent back to be read with another layout, while this was going on.
        if not current or current["status"] != "processing" or current["template_id"] != template_id:
            return False
        conn.execute("DELETE FROM field_history WHERE field_id IN (SELECT id FROM fields WHERE form_id = ?)", (form_id,))
        conn.execute("DELETE FROM fields WHERE form_id = ?", (form_id,))
        if quality is None:
            conn.execute("UPDATE forms SET status = 'error' WHERE id = ?", (form_id,))
        else:
            repeats = json.loads(dec(current["repeats_enc"]) or "{}")
            for field in _apply_repeats(fields, repeats, quality):
                _insert_field(conn, form_id, field)
            status = "ready" if quality.get("ok") else "quality_warning"
            conn.execute("UPDATE forms SET quality = ?, status = ? WHERE id = ?", (json.dumps(quality), status, form_id))
        batch_id = current["batch_id"]
        finished = count_progress(conn, batch_id)
        any_fields = conn.execute(
            "SELECT 1 FROM fields JOIN forms ON forms.id = fields.form_id WHERE forms.batch_id = ? LIMIT 1", (batch_id,)
        ).fetchone()
    return finished and any_fields is not None


def _insert_field(conn, form_id: str, field: dict[str, Any]) -> None:
    conn.execute(
        """INSERT INTO fields
        (id, form_id, field_id, label, field_type, bbox, extracted_enc, normalized, options_enc, reading_enc,
         confidence, flagged, status, tier)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            field["id"],
            form_id,
            field["field_id"],
            field["label"],
            field["field_type"],
            json.dumps(field["bbox"]),
            enc(field["extracted"], conn=conn),
            enc(field["normalized"], conn=conn),
            enc(json.dumps(field["options"]), conn=conn) if field["options"] else "",
            enc(json.dumps(field["reading"]), conn=conn) if field["reading"] else "",
            field["confidence"],
            int(field["flagged"]),
            field["status"],
            field["tier"],
        ),
    )


def read_volatile_batch(batch_id: str) -> None:
    with volatile_lock:
        batch = VOLATILE.get(batch_id)
        form_ids = [form["id"] for form in batch["forms"]] if batch else []
    in_order(form_ids, _read_volatile_form)


def _read_volatile_form(form_id: str) -> None:
    with volatile_lock:
        found = volatile_form(form_id)
        if not found or found[1]["status"] != "queued":
            return
        batch, form = found
        form["status"] = "processing"
        raw, quality, template_id = VOLATILE_IMAGES.get(form_id), form["quality"], batch["template_id"]
    try:
        quality, fields = _read_page(form_id, template_id, raw, quality)
        status = "ready" if quality.get("ok") else "quality_warning"
    except Exception:
        logger.exception("Extraction failed for a form")
        fields, status = [], "error"
    with volatile_lock:
        found = volatile_form(form_id)
        if found:  # not deleted meanwhile
            batch, form = found
            form.update(quality=quality, status=status, fields=_apply_repeats(fields, batch.get("repeats", {}), quality))
            count_volatile_progress(batch)


def queue_interrupted_forms() -> list[str]:
    """Batches that were still being read when Tally last stopped, ready to be read again.

    Call it before the server answers requests, so a form that has just been started is
    never mistaken for one left over from last time.
    """
    with storage.db() as conn:
        rows = conn.execute("SELECT id FROM batches WHERE status = 'processing' ORDER BY rowid").fetchall()
        conn.execute(
            """UPDATE forms SET status = 'queued' WHERE status = 'processing'
            AND batch_id IN (SELECT id FROM batches WHERE status = 'processing')"""
        )
    return [row["id"] for row in rows]


def page_picture(form_id: str) -> tuple[bytes, dict[str, Any], str]:
    """The page as shown in review, with its quality record and layout. Made again if it is not in memory."""
    with volatile_lock:
        found = volatile_form(form_id)
        if found:
            batch, form = found
            quality, template_id, path = form["quality"], batch["template_id"], None
            raw = VOLATILE_IMAGES.get(form_id)
    if not found:
        with storage.db() as conn:
            row = conn.execute(
                """SELECT forms.image_path, forms.quality, batches.template_id
                FROM forms JOIN batches ON batches.id = forms.batch_id WHERE forms.id = ?""",
                (form_id,),
            ).fetchone()
        if not row:
            raise HTTPException(404, "This form is no longer here. It may have been deleted.")
        quality, template_id, raw = json.loads(row["quality"]), row["template_id"], None
        path = Path(row["image_path"]) if row["image_path"] else None
    if raw is None and (path is None or not path.exists()):
        raise HTTPException(404, SCAN_GONE)
    version = pages.version(quality, template_id)
    picture = pages.PAGES.get(form_id, version)
    if picture is None:
        try:
            picture = pages.draw(raw or path.read_bytes(), quality, template_id)
        except FileNotFoundError as exc:  # review finished a moment ago
            raise HTTPException(404, SCAN_GONE) from exc
        except Exception as exc:
            raise HTTPException(422, "This scan cannot be shown. Delete the form and upload a clearer scan.") from exc
        pages.PAGES.put(form_id, version, picture)
    return picture, quality, template_id


SCAN_GONE = "This scan is no longer here. Tally deletes scans when their review is finished."


def every_layout() -> list[str]:
    """A person's own forms first: they added them because they use them."""
    return [*(layout.template_id for layout in layouts.custom()), *layouts.TEMPLATES]


def sort_stack(uploads: list[tuple[str, bytes]]) -> tuple[dict[str, list[int]], set[int]]:
    """Which layout each page belongs to, as page positions by layout, and the pages that matched none."""
    candidates, matched = every_layout(), {}

    def match(position: int) -> None:
        with Image.open(io.BytesIO(uploads[position][1])) as page:
            matched[position] = identify(page, candidates)

    in_order(range(len(uploads)), match)
    found = Counter(template_id for template_id in matched.values() if template_id)
    if not found:
        raise HTTPException(
            422,
            "Tally could not tell which form this is. Choose the form from the list, "
            "or add a blank copy of it first, then upload the scans again.",
        )
    usual, _ = found.most_common(1)[0]
    stacks: dict[str, list[int]] = {}
    for position in range(len(uploads)):
        stacks.setdefault(matched.get(position) or usual, []).append(position)
    return stacks, {position for position in range(len(uploads)) if not matched.get(position)}
