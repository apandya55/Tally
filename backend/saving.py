"""Saving what a person decided: one field, a whole form, an undo, or an answer that repeats on every sheet.

The rules are written once. They work on plain field values, and two small stores put
the result in the database or, for memory-only batches, in memory.
"""

from __future__ import annotations

import json
import time
import uuid
from contextlib import contextmanager
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from backend import storage, views
from backend.storage import (
    VOLATILE,
    VOLATILE_HISTORY,
    VOLATILE_LOCKS,
    dec,
    delete_scans_if_reviewed,
    enc,
    now,
    volatile_form,
    volatile_lock,
)
from eval.layouts import table_cells
from eval.pipeline import normalize_value

MAX_OPTIONS = 3
UNDOABLE = ("extracted", "normalized", "status", "reviewed_at")
AS_READ = ("extracted", "normalized", "tier", "options")


class Decision(BaseModel):
    action: str = Field(pattern="^(confirm|correct|blank|illegible|undo)$")
    value: str | None = None


class ConfirmRequest(BaseModel):
    field_ids: list[str] = Field(min_length=1, max_length=2000)


class FieldDecision(BaseModel):
    id: str = Field(max_length=200)
    action: Literal["confirm", "correct", "blank", "illegible"]
    value: str | None = Field(default=None, max_length=10_000)
    seen: str


class Glance(BaseModel):
    id: str = Field(max_length=200)
    seen: str


class SaveRequest(BaseModel):
    decisions: list[FieldDecision] = Field(default_factory=list, max_length=500)
    glanced: list[Glance] = Field(default_factory=list, max_length=500)


class RepeatRequest(BaseModel):
    field_id: str = Field(max_length=200)
    value: str | None = Field(max_length=10_000)  # null stops repeating
    form_id: str | None = Field(default=None, max_length=80)  # the sheet it was typed on, which is left alone


def other_readings(value: str, options: list[str]) -> list[str]:
    """Up to three different readings, best first, without the one already shown."""
    return [text for text in dict.fromkeys(options) if text and text != value][:MAX_OPTIONS]


def glance_status(text: str) -> str:
    """The decision a quick check records: blank fields are blank, the rest confirmed."""
    return "confirm" if text else "blank"


def _decided(field: dict[str, Any], action: str, value: str | None, stamp: str) -> dict[str, Any]:
    after = {**field, "status": action, "reviewed_at": stamp}
    if action == "correct":
        after.update(extracted=value, normalized=normalize_value(value, field["field_type"]))
    elif action in {"blank", "illegible"}:
        after.update(extracted="", normalized="")
    return after


def _no_ink(reading: dict[str, Any], confidence: float) -> bool:
    """An empty reading Tally is sure of. One it is unsure of has writing it could not read."""
    return not reading["extracted"] and (reading["tier"] == "glance" or confidence >= 0.5)


def with_repeat(field: dict[str, Any], value: str | None, aligned: bool) -> dict[str, Any]:
    """A pending field as it should look when its answer is `value` on every sheet, or None for no such rule.

    It always starts from Tally's own reading, so changing or clearing the rule brings
    that reading back.
    """
    reading = field.get("reading") or {key: field.get(key, []) for key in AS_READ}
    after = {**field, **reading, "reading": None}
    if value is None or _no_ink(reading, field["confidence"]):
        return after
    text, normalized = reading["extracted"], normalize_value(value, field["field_type"])
    same = text.casefold() == value.casefold() or (bool(normalized) and normalized == reading["normalized"])
    if text and not same and reading["tier"] == "glance":
        # Tally clearly read something else, so this sheet may really be different.
        return {**after, "tier": "check", "options": other_readings(text, [value, *reading["options"]]), "reading": reading}
    return {
        **after,
        "extracted": value,
        "normalized": normalized,
        # Tally does not know where the answer is on a page that would not line up.
        "tier": "glance" if aligned else "check",
        "options": other_readings(value, [text, *reading["options"]]),
        "reading": reading,
    }


class _SavedStore:
    """Fields of a retained batch, inside one write transaction."""

    in_memory = False

    def __init__(self, conn, batch_id: str):
        self.conn, self.batch_id = conn, batch_id
        self.cipher = storage.open_cipher()

    def fields(self, form_id: str | None = None, *, pk: str | None = None, field_id: str | None = None) -> list[dict[str, Any]]:
        where, value = next(
            (column, value)
            for column, value in (("fields.id", pk), ("forms.id", form_id), ("fields.field_id", field_id), ("forms.batch_id", self.batch_id))
            if value is not None
        )
        rows = self.conn.execute(
            f"""SELECT fields.*, forms.quality FROM fields JOIN forms ON forms.id = fields.form_id
            WHERE {where} = ? AND forms.batch_id = ? ORDER BY forms.rowid, fields.rowid""",
            (value, self.batch_id),
        ).fetchall()
        return [self._plain(row) for row in rows]

    def _plain(self, row) -> dict[str, Any]:
        return {
            **{key: row[key] for key in ("id", "form_id", "field_id", "label", "field_type", "confidence", "status", "tier", "reviewed_at")},
            "extracted": dec(row["extracted_enc"], self.cipher),
            "normalized": dec(row["normalized"], self.cipher),
            "options": json.loads(dec(row["options_enc"], self.cipher) or "[]"),
            "reading": json.loads(dec(row["reading_enc"], self.cipher) or "null"),
            "aligned": bool(json.loads(row["quality"]).get("alignment", {}).get("ok")),
        }

    def lock(self, pk: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM field_locks WHERE field_id = ?", (pk,)).fetchone()
        return dict(row) if row and row["expires_at"] > time.time() else None

    def unlock(self, pk: str) -> None:
        self.conn.execute("DELETE FROM field_locks WHERE field_id = ?", (pk,))

    def remember(self, before: dict[str, Any], group: str) -> None:
        self.conn.execute(
            """INSERT INTO field_history (field_id, extracted_enc, normalized, status, reviewed_at, created_at, group_id)
            SELECT id, extracted_enc, normalized, status, reviewed_at, ?, ? FROM fields WHERE id = ?""",
            (now(), group, before["id"]),
        )

    def write(self, before: dict[str, Any], after: dict[str, Any]) -> None:
        changes = {key: after[key] for key in ("status", "tier", "reviewed_at") if after[key] != before[key]}
        for key, column in (("extracted", "extracted_enc"), ("normalized", "normalized")):
            if after[key] != before[key]:
                changes[column] = enc(after[key], conn=self.conn) if after[key] else ""
        for key, column in (("options", "options_enc"), ("reading", "reading_enc")):
            if after[key] != before[key]:
                changes[column] = enc(json.dumps(after[key]), conn=self.conn) if after[key] else ""
        if changes:
            names = ", ".join(f"{column} = ?" for column in changes)
            self.conn.execute(f"UPDATE fields SET {names} WHERE id = ?", (*changes.values(), before["id"]))

    def last_group(self, form_id: str) -> list[str]:
        """Fields changed together by the latest save on this form."""
        rows = self.conn.execute(
            """SELECT history.field_id, history.group_id FROM field_history AS history
            JOIN fields ON fields.id = history.field_id WHERE fields.form_id = ? ORDER BY history.id DESC""",
            (form_id,),
        ).fetchall()
        if not rows:
            return []
        group = rows[0]["group_id"]  # saves made before groups existed stand alone
        return [row["field_id"] for row in rows if row["group_id"] == group] if group else [rows[0]["field_id"]]

    def take_back(self, pk: str) -> dict[str, Any] | None:
        """Remove and return what the field held before its latest decision."""
        row = self.conn.execute("SELECT * FROM field_history WHERE field_id = ? ORDER BY id DESC LIMIT 1", (pk,)).fetchone()
        if not row:
            return None
        self.conn.execute("DELETE FROM field_history WHERE id = ?", (row["id"],))
        return {
            "extracted": dec(row["extracted_enc"], self.cipher),
            "normalized": dec(row["normalized"], self.cipher),
            "status": row["status"],
            "reviewed_at": row["reviewed_at"],
        }

    def repeats(self) -> dict[str, str]:
        row = self.conn.execute("SELECT repeats_enc FROM batches WHERE id = ?", (self.batch_id,)).fetchone()
        return json.loads(dec(row["repeats_enc"], self.cipher) or "{}")

    def set_repeats(self, repeats: dict[str, str]) -> None:
        text = enc(json.dumps(repeats), conn=self.conn) if repeats else ""
        self.conn.execute("UPDATE batches SET repeats_enc = ? WHERE id = ?", (text, self.batch_id))

    def finish(self) -> None:
        self.conn.execute(
            """UPDATE batches SET reviewed_fields = (SELECT COUNT(*) FROM fields JOIN forms ON forms.id = fields.form_id
            WHERE forms.batch_id = batches.id AND fields.status != 'pending') WHERE id = ?""",
            (self.batch_id,),
        )


class _MemoryStore:
    """Fields of a memory-only batch, while holding the lock on all of them."""

    in_memory = True

    def __init__(self, batch: dict[str, Any]):
        self.batch, self.batch_id = batch, batch["id"]

    def _all(self):
        return ((form, field) for form in self.batch["forms"] for field in form["fields"])

    def fields(self, form_id: str | None = None, *, pk: str | None = None, field_id: str | None = None) -> list[dict[str, Any]]:
        return [
            {
                "options": [],
                "reading": None,
                **field,
                "form_id": form["id"],
                "aligned": bool(form["quality"].get("alignment", {}).get("ok")),
            }
            for form, field in self._all()
            if pk in {None, field["id"]} and form_id in {None, form["id"]} and field_id in {None, field["field_id"]}
        ]

    def lock(self, pk: str) -> dict[str, Any] | None:
        lock = VOLATILE_LOCKS.get(pk)
        return lock if lock and lock["expires_at"] > time.time() else None

    def unlock(self, pk: str) -> None:
        VOLATILE_LOCKS.pop(pk, None)

    def remember(self, before: dict[str, Any], group: str) -> None:
        order = self.batch["saves"] = self.batch.get("saves", 0) + 1
        entry = {**{key: before[key] for key in UNDOABLE}, "group": group, "order": order}
        VOLATILE_HISTORY.setdefault(before["id"], []).append(entry)

    def write(self, before: dict[str, Any], after: dict[str, Any]) -> None:
        field = next(field for _, field in self._all() if field["id"] == before["id"])
        field.update({key: after[key] for key in {*UNDOABLE, *AS_READ, "reading"}})

    def last_group(self, form_id: str) -> list[str]:
        latest = [
            (history[-1]["order"], field["id"], history[-1]["group"])
            for form, field in self._all()
            if form["id"] == form_id and (history := VOLATILE_HISTORY.get(field["id"]))
        ]
        group = max(latest)[2] if latest else None
        return [pk for _, pk, name in latest if name == group]

    def take_back(self, pk: str) -> dict[str, Any] | None:
        history = VOLATILE_HISTORY.get(pk)
        previous = history.pop() if history else None
        return {key: previous[key] for key in UNDOABLE} if previous else None

    def repeats(self) -> dict[str, str]:
        return dict(self.batch.get("repeats", {}))

    def set_repeats(self, repeats: dict[str, str]) -> None:
        self.batch["repeats"] = repeats

    def finish(self) -> None:
        pass


@contextmanager
def _open(*, batch_id: str | None = None, form_id: str | None = None, pk: str | None = None):
    """The store that holds this batch, form or field. Nothing else can write to it meanwhile."""
    missing = "Batch not found" if batch_id else views.FORM_NOT_FOUND if form_id else "Field not found"
    with volatile_lock:
        if form_id:
            found = volatile_form(form_id)
            batch = found and found[0]
        elif pk:
            batch = next((b for b in VOLATILE.values() for f in b["forms"] for field in f["fields"] if field["id"] == pk), None)
        else:
            batch = VOLATILE.get(batch_id)
        if batch:
            yield _MemoryStore(batch)
            return
    with storage.db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if form_id:
            row = conn.execute("SELECT batch_id FROM forms WHERE id = ?", (form_id,)).fetchone()
        elif pk:
            row = conn.execute(
                "SELECT forms.batch_id FROM fields JOIN forms ON forms.id = fields.form_id WHERE fields.id = ?", (pk,)
            ).fetchone()
        else:
            row = conn.execute("SELECT id AS batch_id FROM batches WHERE id = ?", (batch_id,)).fetchone()
        if not row:
            raise HTTPException(404, missing)
        store = _SavedStore(conn, row["batch_id"])
        yield store
        store.finish()


def _undo_field(store, field: dict[str, Any]) -> dict[str, Any]:
    """Put a field back to what it was before its latest decision."""
    previous = store.take_back(field["id"])
    after = {**field, **(previous or {})}
    if after["status"] == "pending" and after["reading"]:
        # The answer it was given from another sheet may have changed since.
        after = with_repeat(after, store.repeats().get(field["field_id"]), field["aligned"])
    store.write(field, after)
    store.unlock(field["id"])
    return after


def _clean_up(store) -> str | None:
    return None if store.in_memory else delete_scans_if_reviewed(store.batch_id)


def decide(pk: str, decision: Decision, token: str | None, reviewer: str) -> dict[str, Any]:
    """Record one decision on a field this reviewer has open."""
    if decision.action == "correct" and decision.value is None:
        raise HTTPException(400, "Corrected value required")
    with _open(pk=pk) as store:
        field = store.fields(pk=pk)[0]
        lock = store.lock(pk)
        if not lock or lock["token"] != token:
            raise HTTPException(409, "Review lock expired or missing; reopen this field")
        if reviewer != lock["reviewer"]:
            raise HTTPException(409, "Reviewer does not own this field lock")
        if decision.action == "undo":
            after = _undo_field(store, field)
        else:
            after = _decided(field, decision.action, decision.value, now())
            store.remember(field, uuid.uuid4().hex)
            store.write(field, after)
            store.unlock(pk)
    response = {"ok": True, "field_id": pk, "status": after["status"]}
    warning = _clean_up(store)
    return {**response, "cleanup_warning": warning} if warning else response


def confirm_glanced(batch_id: str, request: ConfirmRequest) -> dict[str, Any]:
    """Record a person's quick check of several high-confidence readings at once.

    Only pending fields in the glance tier qualify, and each one was shown beside
    its handwriting. Fields another tab is editing are left for it.
    """
    wanted, done, stamp, group = set(request.field_ids), [], now(), uuid.uuid4().hex
    with _open(batch_id=batch_id) as store:
        for field in store.fields():
            if field["id"] not in wanted or field["status"] != "pending" or field["tier"] != "glance":
                continue
            lock = store.lock(field["id"])
            if lock and lock["reviewer"] != "local-user":
                continue
            store.remember(field, group)
            store.write(field, {**field, "status": glance_status(field["extracted"]), "reviewed_at": stamp})
            store.unlock(field["id"])
            done.append(field["id"])
    response = {"ok": True, "confirmed": done}
    warning = _clean_up(store)
    return {**response, "cleanup_warning": warning} if warning else response


def _check(item: FieldDecision | Glance, field: dict[str, Any] | None, lock: dict[str, Any] | None, reviewer: str) -> str | None:
    """Why this item cannot be saved, or None."""
    if field is None:
        return "not_found"
    if lock and lock["reviewer"] != reviewer:
        return "locked"
    glanced = isinstance(item, Glance)
    if field["status"] != "pending" and (glanced or item.action == "confirm"):
        return "already_decided"
    if glanced and field["tier"] != "glance":
        return "needs_own_check"
    if item.seen == field["extracted"]:
        return None
    # Someone typed an answer over Tally's own reading, and a repeated answer was filled in
    # just before the save arrived. What they typed still stands. Agreeing with a value does
    # not, because it would approve one they never saw.
    typed_over_reading = not glanced and item.action != "confirm" and field["status"] == "pending" and field["reading"]
    return None if typed_over_reading and item.seen == field["reading"]["extracted"] else "changed"


def save_form(form_id: str, request: SaveRequest, reviewer: str) -> dict[str, Any]:
    """Save everything a person decided on one form, together, so it can be undone together."""
    for item in request.decisions:
        if item.action == "correct" and item.value is None:
            raise HTTPException(400, "A corrected answer needs a value. Type the answer, or mark the field blank.")
    stamp, group, skipped, saved = now(), uuid.uuid4().hex, [], set()
    with _open(form_id=form_id) as store:
        fields = {field["id"]: field for field in store.fields(form_id)}
        for item in [*request.decisions, *request.glanced]:
            field = fields.get(item.id)
            lock = store.lock(item.id) if field else None
            reason = "already_decided" if item.id in saved else _check(item, field, lock, reviewer)
            if reason:
                skipped.append({"id": item.id, "reason": reason})
                continue
            action, value = (glance_status(field["extracted"]), None) if isinstance(item, Glance) else (item.action, item.value)
            if (action == "confirm" and not field["extracted"]) or (action == "correct" and not value.strip()):
                action = "blank"  # agreeing that nothing is written, or clearing the box
            fields[item.id] = after = _decided(field, action, value, stamp)
            store.remember(field, group)
            store.write(field, after)
            store.unlock(item.id)
            saved.add(item.id)
    _clean_up(store)
    return _saved(form_id, store.batch_id, skipped)


def _saved(form_id: str, batch_id: str, skipped: list[dict[str, str]]) -> dict[str, Any]:
    return {"ok": True, "form": views.form_detail(form_id), "batch": views.batch_brief(batch_id), "skipped": skipped}


def undo_form(form_id: str, reviewer: str) -> dict[str, Any]:
    """Take back the most recent save on a form, all of it or none of it."""
    with _open(form_id=form_id) as store:
        group = store.last_group(form_id)
        if not group:
            raise HTTPException(409, "There is nothing to undo on this form.")
        locks = ((pk, store.lock(pk)) for pk in group)
        skipped = [{"id": pk, "reason": "locked"} for pk, lock in locks if lock and lock["reviewer"] != reviewer]
        if not skipped:
            for field in store.fields(form_id):
                if field["id"] in group:
                    _undo_field(store, field)
    return _saved(form_id, store.batch_id, skipped)


def repeat_answer(batch_id: str, request: RepeatRequest) -> dict[str, Any]:
    """Use one answer, such as the event name, on every sheet that is not checked yet or not read yet."""
    value = None if request.value is None else " ".join(request.value.split())
    if value == "":
        raise HTTPException(400, "Type the answer first, then use it on every sheet.")
    changed, forms = 0, []
    with _open(batch_id=batch_id) as store:
        same = store.fields(field_id=request.field_id)
        if not same:
            raise HTTPException(404, "That answer is not on the forms in this batch.")
        on_form = store.fields(same[0]["form_id"])
        cells = table_cells([field["label"] for field in on_form])
        if any(on_form[position]["field_id"] == request.field_id for position in cells):
            raise HTTPException(400, "Answers in the table belong to one person, so they cannot be used on every sheet.")
        repeats = store.repeats()
        repeats.pop(request.field_id, None)
        store.set_repeats(repeats if value is None else {**repeats, request.field_id: value})
        for field in same:
            if field["status"] != "pending" or field["form_id"] == request.form_id:
                continue
            after = with_repeat(field, value, field["aligned"])
            store.write(field, after)
            if (after["extracted"], after["tier"]) != (field["extracted"], field["tier"]):
                changed += 1
                forms.append(field["form_id"])
    return {"ok": True, "changed": changed, "forms": forms}
