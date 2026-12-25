"""Review while reading: group saves, undo, repeated answers, mixed stacks and the page picture.

Most of these are about storage and timing, so reading is replaced by a stand-in.
"""

from __future__ import annotations

import base64
import io
import json
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from backend import pages, reading, saving, storage
from eval.alignment import Alignment
from tests.conftest import LOCAL_HEADERS

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
BOTH = pytest.mark.parametrize("retention", ["delete_after_review", "no_retention"])
UPRIGHT = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
# (field id, label, type, reading, tier, other readings)
FIELDS = [
    ("event", "Event", "free_text", "Pantry dey", "check", ["Pantry day", "Party day"]),
    ("date", "Date", "date", "12/19/2026", "glance", []),
    ("name", "Name", "name", "Ana Ruiz", "check", ["Ann Ruiz"]),
    ("zip", "ZIP", "zip", "02138", "glance", []),
    ("notes", "Notes", "free_text", "", "glance", []),
]


def _field(form_id, spec):
    field_id, label, kind, text, tier, options = spec
    return {
        "id": f"{form_id}:{field_id}", "form_id": form_id, "field_id": field_id, "label": label, "field_type": kind,
        "bbox": [50, 50, 200, 30], "extracted": text, "normalized": text.lower(), "confidence": 0.9 if tier == "glance" else 0.3,
        "tier": tier, "flagged": True, "status": "pending", "reviewed_at": None, "options": options,
    }  # fmt: skip


def _page(number: int) -> bytes:
    """A page whose width says which one it is, so the stand-in reader can tell them apart."""
    buffer = io.BytesIO()
    Image.new("RGB", (900 + number, 1200), "white").save(buffer, "PNG")
    return buffer.getvalue()


class Reader:
    """Reads instantly, except pages held back until a test lets them go."""

    def __init__(self):
        self.held: dict[int, threading.Event] = {}
        self.fields: dict[int, list] = {}
        self.broken: set[int] = set()
        self.unaligned: set[int] = set()
        self.started: list[int] = []

    def hold(self, *numbers):
        self.held.update({number: threading.Event() for number in numbers})

    def let_go(self, *numbers):
        for number in numbers or tuple(self.held):
            self.held[number].set()

    def align(self, image, template_id):
        number = image.width - 900
        self.started.append(number)
        if number in self.held:
            assert self.held[number].wait(20)
        if number in self.broken:
            raise RuntimeError("a page that breaks the reader")
        image.number = number
        ok = number not in self.unaligned
        return Alignment(image, ok, 50, "" if ok else "no match", UPRIGHT if ok else None)

    def extract(self, form_id, template_id, image):
        if image is None:
            return [_field(form_id, (*spec[:3], "", "check", [])) | {"confidence": 0.02} for spec in FIELDS]
        return [_field(form_id, spec) for spec in self.fields.get(image.number, FIELDS)]


@pytest.fixture()
def reader(monkeypatch):
    stand_in = Reader()
    monkeypatch.setattr(reading, "align_to_template", stand_in.align)
    monkeypatch.setattr(reading, "extract_fields", stand_in.extract)
    monkeypatch.setattr(reading, "fields_outside", lambda template_id, matrix: [])
    yield stand_in
    stand_in.let_go()


class Api:
    def __init__(self, client):
        self.client, self.uploads = client, []

    def get(self, url, status=200):
        response = self.client.get(url, headers=LOCAL_HEADERS)
        assert response.status_code == status, response.text
        return response.json()

    def post(self, url, body=None, status=200):
        response = self.client.post(url, headers=LOCAL_HEADERS, json=body)
        assert response.status_code == status, response.text
        return response.json()

    def upload(self, count, retention="delete_after_review"):
        """Upload pages 1 to count and wait until all are read."""
        response = self.client.post(
            "/api/batches",
            headers=LOCAL_HEADERS,
            data={"template_id": "pantry_intake", "retention": retention},
            files=[("files", (f"{n}.png", _page(n), "image/png")) for n in range(1, count + 1)],
        )
        assert response.status_code == 200, response.text
        return response.json()["id"]

    def start_upload(self, count, retention="delete_after_review"):
        """Upload in the background, as a browser sees it, and return the batch id once pages are being read."""
        before = {batch["id"] for batch in self.get("/api/batches")}
        thread = threading.Thread(target=self.upload, args=(count, retention), daemon=True)
        thread.start()
        self.uploads.append(thread)
        batch = until(lambda: next((b["id"] for b in self.get("/api/batches") if b["id"] not in before), None))
        until(lambda: len(self.forms(batch)) == count)
        return batch

    def progress(self, batch):
        return self.get(f"/api/batches/{batch}/progress")

    def forms(self, batch):
        return [form["id"] for form in self.progress(batch)["forms"]]

    def values(self, form):
        return {f["field_id"]: (f["value"], f["tier"], f["status"]) for f in self.get(f"/api/forms/{form}")["fields"]}

    def save(self, form, **changes):
        """Save every pending field of a form the way the review page does."""
        fields = [field for field in self.get(f"/api/forms/{form}")["fields"] if field["status"] == "pending"]
        body = {"decisions": [], "glanced": []}
        for field in fields:
            item = {"id": field["id"], "seen": field["value"]}
            if field["field_id"] in changes:
                body["decisions"].append({**item, "action": "correct", "value": changes[field["field_id"]]})
            elif field["tier"] == "check":
                body["decisions"].append({**item, "action": "confirm", "value": field["value"]})
            else:
                body["glanced"].append(item)
        return self.post(f"/api/forms/{form}/decisions", body)

    def finish(self):
        for thread in self.uploads:
            thread.join(20)
            assert not thread.is_alive()


def until(check, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        found = check()
        if found:
            return found
        time.sleep(0.01)
    raise AssertionError("waited too long")


@pytest.fixture()
def api(isolated_app, reader):
    return Api(isolated_app[0])


def _scans(tmp, batch):
    return sorted((tmp / "uploads" / batch).glob("*")) if (tmp / "uploads" / batch).exists() else []


# Review while reading


@BOTH
def test_saving_while_other_forms_are_being_read(api, reader, retention):
    reader.hold(2, 3)
    batch = api.start_upload(3, retention)
    until(lambda: api.progress(batch)["processed_forms"] == 1)
    state = api.progress(batch)
    assert state["status"] == "processing"
    assert [(form["filename"], form["field_count"], form["pending"]) for form in state["forms"]] == [
        ("Form 1", 5, 5), ("Form 2", 0, 0), ("Form 3", 0, 0),
    ]  # fmt: skip
    first = state["forms"][0]["id"]
    saved = api.save(first, name="Ana Lopez")
    assert saved["skipped"] == []
    assert saved["batch"]["pending_review"] == 0
    assert saved["batch"]["people_count"] is None  # two forms are still to come
    assert {field["status"] for field in saved["form"]["fields"]} == {"confirm", "correct", "blank"}
    assert api.client.get(f"/api/batches/{batch}/export", headers=LOCAL_HEADERS).status_code == 409
    reader.let_go()
    api.finish()
    state = api.progress(batch)
    assert (state["status"], state["processed_forms"], state["pending_review"]) == ("review", 3, 10)
    assert api.values(first)["name"] == ("Ana Lopez", "check", "correct")


def test_scans_are_deleted_only_after_the_last_form_is_read_and_checked(api, reader, isolated_app):
    _, tmp = isolated_app
    reader.hold(3)
    batch = api.start_upload(3)
    until(lambda: api.progress(batch)["processed_forms"] == 2)
    for form in api.forms(batch)[:2]:
        assert "cleanup_warning" not in api.save(form)["batch"]
    assert len(_scans(tmp, batch)) == 3
    reader.let_go()
    api.finish()
    last = api.forms(batch)[2]
    assert len(_scans(tmp, batch)) == 3
    finished = api.save(last)
    assert finished["form"]["page_url"] is None
    assert finished["batch"]["status"] == "review"
    assert not (tmp / "uploads" / batch).exists()


def test_scans_are_deleted_when_the_last_form_to_finish_cannot_be_read(api, reader, isolated_app):
    """Everything else is already checked, so nobody will save anything after this."""
    _, tmp = isolated_app
    reader.hold(2)
    reader.broken.add(2)
    batch = api.start_upload(2)
    until(lambda: api.progress(batch)["processed_forms"] == 1)
    api.save(api.forms(batch)[0])
    assert len(_scans(tmp, batch)) == 2
    reader.let_go()
    api.finish()
    state = api.progress(batch)
    assert [form["status"] for form in state["forms"]] == ["ready", "error"]
    assert (state["status"], state["processed_forms"]) == ("review", 2)
    assert _scans(tmp, batch) == []


def test_a_batch_nobody_could_read_keeps_its_scans(api, reader, isolated_app):
    reader.broken.update({1, 2})
    batch = api.upload(2)
    assert api.progress(batch)["status"] == "review"
    assert len(_scans(isolated_app[1], batch)) == 2


@BOTH
def test_deleting_a_form_or_batch_while_it_is_being_read(api, reader, retention, isolated_app):
    reader.hold(1, 2)
    batch = api.start_upload(3, retention)
    until(lambda: len(reader.started) >= min(2, reading.READERS))
    first = api.forms(batch)[0]
    assert api.client.delete(f"/api/forms/{first}", headers=LOCAL_HEADERS).status_code == 200
    assert api.progress(batch)["total_forms"] == 2
    reader.let_go()
    api.finish()
    state = api.progress(batch)
    assert (state["status"], state["total_forms"], state["processed_forms"]) == ("review", 2, 2)
    api.get(f"/api/forms/{first}", 404)
    assert pages.PAGES._pages.keys().isdisjoint({first})

    reader.started.clear()
    reader.hold(1, 2)
    gone = api.start_upload(2, retention)
    forms = api.forms(gone)
    until(lambda: reader.started)
    assert api.client.delete(f"/api/batches/{gone}", headers=LOCAL_HEADERS).status_code == 200
    reader.let_go()
    api.finish()
    api.get(f"/api/batches/{gone}/progress", 404)
    assert pages.PAGES._pages.keys().isdisjoint(forms)
    with storage.db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM fields WHERE form_id IN (?, ?)", forms).fetchone()[0] == 0


def test_forms_are_started_in_order_and_two_uploads_share_the_limit(api, reader):
    count = reading.READERS + 2
    reader.hold(*range(1, count + 1))
    api.start_upload(count)
    api.start_upload(count)
    until(lambda: len(reader.started) == reading.READERS)
    time.sleep(0.1)
    assert len(reader.started) == reading.READERS
    assert 1 in reader.started
    reader.let_go()
    api.finish()


def test_reading_picks_up_where_it_stopped(api, reader):
    batch = api.upload(3)
    done, *rest = api.forms(batch)
    api.save(done, name="Kept")
    with storage.db() as conn:  # as if Tally was closed while the second form was being read
        conn.execute("DELETE FROM fields WHERE form_id IN (?, ?)", rest)
        conn.execute("UPDATE forms SET status = 'processing' WHERE id = ?", (rest[0],))
        conn.execute("UPDATE forms SET status = 'queued' WHERE id = ?", (rest[1],))
        conn.execute("UPDATE batches SET status = 'processing', processed_forms = 1")
    reader.started.clear()
    for batch_id in reading.queue_interrupted_forms():
        reading.read_saved_batch(batch_id)
    state = api.progress(batch)
    assert (state["status"], state["processed_forms"], state["pending_review"]) == ("review", 3, 10)
    assert sorted(reader.started) == [2, 3]
    assert api.values(done)["name"][0] == "Kept"


def test_the_layout_can_be_changed_while_pages_are_still_being_read(api, reader):
    reader.hold(2)
    batch = api.start_upload(2)
    until(lambda: api.progress(batch)["processed_forms"] == 1)
    layouts_read = []
    plain = reader.extract
    reading.extract_fields = lambda form, template, image: layouts_read.append(template) or plain(form, template, image)
    changing = threading.Thread(target=api.post, args=(f"/api/batches/{batch}/layout", {"template_id": "survey_8q"}), daemon=True)
    changing.start()
    until(lambda: api.get(f"/api/batches/{batch}")["template_id"] == "survey_8q")
    reader.let_go()
    changing.join(20)
    api.finish()
    until(lambda: api.progress(batch)["status"] == "review")
    # The page that was being read with the old layout was thrown away and read again.
    assert layouts_read.count("survey_8q") == 2
    assert api.progress(batch)["field_count"] == 10


# Saving a form


@BOTH
def test_items_that_cannot_be_saved_are_skipped_and_the_rest_are_kept(api, retention):
    batch = api.upload(1, retention)
    form = api.forms(batch)[0]
    body = {
        "decisions": [
            {"id": f"{form}:event", "action": "confirm", "value": None, "seen": "Pantry day"},  # an old value was on screen
            {"id": f"{form}:nothing", "action": "blank", "value": None, "seen": ""},
        ],
        "glanced": [
            {"id": f"{form}:name", "seen": "Ana Ruiz"},  # Tally is unsure of this one
            {"id": f"{form}:date", "seen": "12/19/2026"},
            {"id": f"{form}:zip", "seen": "02139"},
        ],
    }
    result = api.post(f"/api/forms/{form}/decisions", body)
    assert {item["id"].split(":")[1]: item["reason"] for item in result["skipped"]} == {
        "event": "changed", "nothing": "not_found", "name": "needs_own_check", "zip": "changed",
    }  # fmt: skip
    assert result["batch"]["pending_review"] == 4
    again = api.post(f"/api/forms/{form}/decisions", {"glanced": [{"id": f"{form}:date", "seen": "12/19/2026"}]})
    assert again["skipped"] == [{"id": f"{form}:date", "reason": "already_decided"}]


@BOTH
def test_a_saved_answer_can_be_changed_again(api, retention):
    batch = api.upload(2, retention)
    form = api.forms(batch)[0]
    api.save(form, name="Ana Lopez")

    def change(seen, **decision):
        return api.post(f"/api/forms/{form}/decisions", {"decisions": [{"id": f"{form}:name", "seen": seen, **decision}]})

    assert change("Ana Ruiz", action="correct", value="Wrong")["skipped"][0]["reason"] == "changed"
    assert change("Ana Lopez", action="confirm")["skipped"][0]["reason"] == "already_decided"
    assert change("Ana Lopez", action="correct", value="Ana Li")["skipped"] == []
    assert api.values(form)["name"] == ("Ana Li", "check", "correct")
    assert change("Ana Li", action="correct", value="  ")["skipped"] == []
    assert api.values(form)["name"] == ("", "check", "blank")
    api.post(f"/api/forms/{form}/decisions", {"decisions": [{"id": f"{form}:name", "seen": "", "action": "correct"}]}, 400)


@BOTH
def test_undo_takes_back_one_save_at_a_time(api, retention):
    batch = api.upload(2, retention)
    form, other = api.forms(batch)
    before = api.values(form)
    api.save(other)
    api.save(form, name="Ana Lopez")
    after = api.values(form)
    api.post(f"/api/forms/{form}/decisions", {"decisions": [{"id": f"{form}:name", "seen": "Ana Lopez", "action": "illegible"}]})

    undone = api.post(f"/api/forms/{form}/undo")
    assert undone["skipped"] == [] and undone["ok"] is True
    assert api.values(form) == after
    assert api.post(f"/api/forms/{form}/undo")["batch"]["pending_review"] == 5
    assert api.values(form) == before
    assert api.progress(batch)["forms"][1]["pending"] == 0  # the other form is untouched
    assert "nothing to undo" in api.post(f"/api/forms/{form}/undo", status=409)["detail"]


@BOTH
def test_a_field_someone_else_has_open_is_left_for_them(api, retention):
    batch = api.upload(1, retention)
    form = api.forms(batch)[0]
    api.post(f"/api/fields/{form}:name/lock", {"reviewer": "reviewer-two"})
    result = api.save(form)
    assert result["skipped"] == [{"id": f"{form}:name", "reason": "locked"}]
    assert result["batch"]["pending_review"] == 1


@BOTH
def test_two_saves_racing_on_one_form(api, retention):
    batch = api.upload(2, retention)
    form = api.forms(batch)[0]
    ready, results = threading.Barrier(2), []

    def save(value):
        body = {
            "decisions": [{"id": f"{form}:name", "seen": "Ana Ruiz", "action": "correct", "value": value}],
            "glanced": [{"id": f"{form}:zip", "seen": "02138"}],
        }
        ready.wait()
        results.append((value, api.post(f"/api/forms/{form}/decisions", body)))

    threads = [threading.Thread(target=save, args=(value,)) for value in ("First", "Second")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    (winner, _), = [item for item in results if not item[1]["skipped"]]
    (_, late), = [item for item in results if item[1]["skipped"]]
    assert {item["reason"] for item in late["skipped"]} == {"changed", "already_decided"}
    assert api.values(form)["name"][0] == winner
    assert api.post(f"/api/forms/{form}/undo")["batch"]["pending_review"] == 10


# One answer on every sheet


@BOTH
def test_a_repeated_answer_reaches_other_forms_and_ones_read_later(api, reader, retention):
    blank = [(*spec[:3], "", "glance", []) if spec[0] == "event" else spec for spec in FIELDS]
    sure = [(*spec[:3], "Clothing swap", "glance", ["Clothes swap"]) if spec[0] == "event" else spec for spec in FIELDS]
    alike = [(*spec[:3], "pantry day", "glance", []) if spec[0] == "event" else spec for spec in FIELDS]
    unread = [(*spec[:3], "", "check", []) if spec[0] == "event" else spec for spec in FIELDS]
    reader.fields = {2: blank, 3: sure, 4: alike, 5: unread, 7: sure}
    reader.hold(6, 7)
    batch = api.start_upload(7, retention)
    until(lambda: api.progress(batch)["processed_forms"] == 5)
    forms = api.forms(batch)
    api.save(forms[0], event="Pantry day")
    result = api.post(f"/api/batches/{batch}/repeat", {"field_id": "event", "value": "Pantry day"})
    assert result == {"ok": True, "changed": 3, "forms": forms[2:5]}
    reader.let_go()
    api.finish()
    assert [api.values(form)["event"] for form in forms] == [
        ("Pantry day", "check", "correct"),
        ("", "glance", "pending"),  # nothing is written there
        ("Clothing swap", "check", "pending"),  # Tally clearly read something else
        ("Pantry day", "glance", "pending"),
        ("Pantry day", "glance", "pending"),
        ("Pantry day", "glance", "pending"),  # read after the rule was set
        ("Clothing swap", "check", "pending"),
    ]
    options = {f["field_id"]: f["options"] for f in api.get(f"/api/forms/{forms[2]}")["fields"]}
    assert options["event"] == ["Pantry day", "Clothes swap"]
    options = {f["field_id"]: f["options"] for f in api.get(f"/api/forms/{forms[5]}")["fields"]}
    assert options["event"] == ["Pantry dey", "Party day"]


@BOTH
def test_a_repeated_answer_can_be_corrected_or_stopped(api, retention):
    batch = api.upload(3, retention)
    first, second, third = api.forms(batch)
    original = api.values(second)

    def repeat(value):
        return api.post(f"/api/batches/{batch}/repeat", {"field_id": "event", "value": value, "form_id": first})

    assert repeat("Pantry dya")["forms"] == [second, third]
    assert api.get(f"/api/batches/{batch}")["repeats"] == {"event": "Pantry dya"}
    api.save(third)
    assert repeat("Pantry day")["forms"] == [second]
    assert api.values(second)["event"] == ("Pantry day", "glance", "pending")
    # Taking a save back shows the answer as it is repeated now, not the old mistake.
    api.post(f"/api/forms/{third}/undo")
    assert api.values(third)["event"] == ("Pantry day", "glance", "pending")
    assert repeat(None)["changed"] == 2
    assert api.values(second) == original
    assert api.values(first) == original
    api.post(f"/api/batches/{batch}/repeat", {"field_id": "event", "value": "  "}, 400)
    api.post(f"/api/batches/{batch}/repeat", {"field_id": "nope", "value": "x"}, 404)


@BOTH
def test_an_answer_typed_just_before_a_repeat_is_kept_but_agreement_is_not(api, retention):
    batch = api.upload(1, retention)
    form = api.forms(batch)[0]
    api.post(f"/api/batches/{batch}/repeat", {"field_id": "event", "value": "Pantry day"})
    item = {"id": f"{form}:event", "seen": "Pantry dey"}
    agreed = api.post(f"/api/forms/{form}/decisions", {"decisions": [{**item, "action": "confirm"}]})
    assert agreed["skipped"][0]["reason"] == "changed"
    typed = api.post(f"/api/forms/{form}/decisions", {"decisions": [{**item, "action": "correct", "value": "Pantry day"}]})
    assert typed["skipped"] == []


def test_answers_in_a_table_cannot_be_repeated(api, reader):
    rows = [(f"name_{row}", f"Name (row {row})", "name", "Ana", "check", []) for row in (1, 2)]
    reader.fields = {1: [*FIELDS, *rows]}
    batch = api.upload(1)
    refused = api.post(f"/api/batches/{batch}/repeat", {"field_id": "name_1", "value": "Ana"}, 400)
    assert "one person" in refused["detail"]


def test_a_page_that_did_not_line_up_still_needs_its_own_check(api, reader):
    reader.unaligned.add(2)
    batch = api.upload(2)
    api.post(f"/api/batches/{batch}/repeat", {"field_id": "event", "value": "Pantry day"})
    form = api.forms(batch)[1]
    assert api.values(form)["event"] == ("Pantry day", "check", "pending")
    detail = api.get(f"/api/forms/{form}")
    assert detail["aligned"] is False and detail["page_url"]


# Stacks with more than one kind of form


def _upload_auto(client, names, **data):
    files = [("files", (name, (SAMPLES / name).read_bytes() if isinstance(name, str) else name, "image/png")) for name in names]
    return client.post("/api/batches", headers=LOCAL_HEADERS, data={"template_id": "auto", **data}, files=files)


def _cat_photo() -> bytes:
    image = Image.new("RGB", (850, 1100), "white")
    ImageDraw.Draw(image).ellipse((200, 300, 600, 800), fill=(120, 90, 60))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


@BOTH
def test_a_mixed_stack_becomes_one_batch_per_form(isolated_app, reader, monkeypatch, retention):
    client, _ = isolated_app
    names = ["practice_pantry_intake_scan.png", "practice_event_signin_scan.png", "practice_pantry_intake_photo.png"]
    files = [("files", (name, (SAMPLES / name).read_bytes(), "image/png")) for name in names]
    files.append(("files", ("other.png", _cat_photo(), "image/png")))
    monkeypatch.setattr(reading, "align_to_template", lambda image, template: Alignment(image, False, note="no match"))
    response = client.post(
        "/api/batches", headers=LOCAL_HEADERS, data={"template_id": "auto", "batch_name": "Saturday", "retention": retention}, files=files
    )
    assert response.status_code == 200, response.text
    first = response.json()
    (other,) = first["also_created"]
    assert (first["template_id"], first["total_forms"], first["unmatched_pages"]) == ("pantry_intake", 3, 1)
    assert (other["template_id"], other["total_forms"]) == ("event_signin", 1)
    assert first["name"].startswith("Saturday (") and first["name"] != other["name"]
    # Numbers are places in the stack of paper.
    detail = client.get(f"/api/batches/{first['id']}", headers=LOCAL_HEADERS).json()
    assert [form["filename"] for form in detail["forms"]] == ["Form 1", "Form 3", "Form 4"]
    assert detail["forms"][2]["quality"]["issues"] == [reading.UNMATCHED]
    state = client.get(f"/api/batches/{other['id']}/progress", headers=LOCAL_HEADERS).json()
    assert (state["status"], state["forms"][0]["filename"]) == ("review", "Form 2")


def test_one_odd_page_does_not_suggest_another_form_for_the_whole_batch(api, reader, monkeypatch):
    reader.unaligned.add(2)
    monkeypatch.setattr("backend.app.identify", lambda image, others: others[0])
    batch = api.upload(2)
    assert api.get(f"/api/batches/{batch}/layout-match") == {"template_id": None}


def test_nothing_in_the_stack_matches(isolated_app, reader):
    client, tmp = isolated_app
    response = client.post(
        "/api/batches", headers=LOCAL_HEADERS, data={"template_id": "auto"}, files={"files": ("cat.png", _cat_photo(), "image/png")}
    )
    assert response.status_code == 422
    assert "blank copy" in response.json()["detail"]
    assert client.get("/api/batches", headers=LOCAL_HEADERS).json() == []
    assert list((tmp / "uploads").iterdir()) == []


# What is stored, and what is not


def test_other_readings_are_encrypted_on_disk(api, isolated_app):
    _, tmp = isolated_app
    batch = api.upload(2)
    form = api.forms(batch)[0]
    api.post(f"/api/batches/{batch}/repeat", {"field_id": "event", "value": "Winter coat drive"})
    api.save(form, name="Beatriz Quill")
    fields = {field["field_id"]: field for field in api.get(f"/api/forms/{form}")["fields"]}
    assert fields["name"]["options"] == ["Ann Ruiz"]
    assert fields["event"]["options"] == ["Pantry dey", "Pantry day", "Party day"]
    everything = b"".join(path.read_bytes() for path in tmp.rglob("*") if path.is_file() and "tally.sqlite3" in path.name)
    assert b"Name" in everything  # labels are not secret, so this is really the database
    for text in ("Ann Ruiz", "Ana Ruiz", "Pantry d", "Party day", "Winter coat", "Beatriz"):
        assert text.encode() not in everything
        assert base64.b64encode(text.encode())[:8] not in everything


def test_a_workspace_from_an_older_version_opens_with_everything_in_it(isolated_app, monkeypatch):
    client, tmp = isolated_app
    old = tmp / "old.sqlite3"
    monkeypatch.setattr(storage, "DB_PATH", old)
    with sqlite3.connect(old) as conn:
        conn.executescript(
            """
            CREATE TABLE batches (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', template_id TEXT NOT NULL,
                retention TEXT NOT NULL, status TEXT NOT NULL, total_forms INTEGER NOT NULL, reviewed_fields INTEGER NOT NULL DEFAULT 0,
                processed_forms INTEGER NOT NULL DEFAULT 0, last_field_id TEXT);
            CREATE TABLE forms (id TEXT PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
                filename TEXT NOT NULL, image_path TEXT, quality TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL DEFAULT 'ready');
            CREATE TABLE fields (id TEXT PRIMARY KEY, form_id TEXT NOT NULL REFERENCES forms(id) ON DELETE CASCADE, field_id TEXT NOT NULL,
                label TEXT NOT NULL, field_type TEXT NOT NULL, bbox TEXT NOT NULL, extracted_enc TEXT NOT NULL DEFAULT '',
                normalized TEXT NOT NULL DEFAULT '', confidence REAL NOT NULL DEFAULT 0, flagged INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'pending', reviewed_at TEXT, reviewer TEXT NOT NULL DEFAULT 'local-user',
                tier TEXT NOT NULL DEFAULT 'check', UNIQUE(form_id, field_id));
            CREATE TABLE field_history (id INTEGER PRIMARY KEY AUTOINCREMENT, field_id TEXT NOT NULL, extracted_enc TEXT NOT NULL,
                normalized TEXT NOT NULL, status TEXT NOT NULL, reviewed_at TEXT, created_at TEXT NOT NULL);
            CREATE TABLE workspace_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """
        )
    cipher = storage.open_cipher(create=True)

    def secret(text):
        return cipher.encrypt(text.encode()).decode()

    with sqlite3.connect(old) as conn:
        conn.execute("INSERT INTO batches VALUES ('b', '2026', 'Old', 'pantry_intake', 'delete_after_review', 'review', 1, 1, 1, NULL)")
        conn.execute("INSERT INTO forms VALUES ('f', 'b', 'Form 1', NULL, '{}', 'ready')")
        for name, text, status in (("a", "Ana", "correct"), ("b", "Bo", "confirm")):
            conn.execute(
                "INSERT INTO fields (id, form_id, field_id, label, field_type, bbox, extracted_enc, normalized, status) VALUES (?, 'f', ?, ?, 'name', '[0,0,9,9]', ?, ?, ?)",
                (f"f:{name}", name, name, secret(text), secret(text.lower()), status),
            )
            conn.execute(
                "INSERT INTO field_history (field_id, extracted_enc, normalized, status, created_at) VALUES (?, ?, ?, 'pending', '2026')",
                (f"f:{name}", secret(f"{text}?"), secret(text.lower())),
            )
    storage.init_db()
    storage.init_db()  # opening it twice changes nothing
    api = Api(client)
    form = api.get("/api/batches/b")["forms"][0]
    assert [(field["value"], field["options"]) for field in form["fields"]] == [("Ana", []), ("Bo", [])]
    assert form["page_url"] is None
    # Decisions saved before groups existed are undone one at a time, newest first.
    assert api.post("/api/forms/f/undo")["batch"]["pending_review"] == 1
    assert api.values("f") == {"a": ("Ana", "check", "correct"), "b": ("Bo?", "check", "pending")}


def test_a_different_key_is_still_refused_after_many_saves(api, isolated_app):
    from cryptography.fernet import Fernet

    _, tmp = isolated_app
    batch = api.upload(2)
    form = api.forms(batch)[0]
    api.save(form)
    key = (tmp / ".key").read_bytes()
    (tmp / ".key").write_bytes(Fernet.generate_key())
    assert "key" in api.post(f"/api/forms/{form}/undo", status=503)["detail"]
    with storage.db() as conn, pytest.raises(storage.KeyRecoveryError):
        storage.enc("a new value", conn=conn)
    (tmp / ".key").write_bytes(key)
    assert api.post(f"/api/forms/{form}/undo")["batch"]["pending_review"] == 10


@BOTH
def test_the_page_picture(api, isolated_app, retention):
    client, _ = isolated_app
    batch = api.upload(1, retention)
    form = api.get(f"/api/forms/{api.forms(batch)[0]}")
    assert form["batch_id"] == batch
    assert form["page_url"] == f"/api/forms/{form['id']}/page"
    assert (form["page_size"], form["aligned"]) == ([850, 1100], True)
    held = pages.PAGES._pages[form["id"]][1]  # made while reading, before anyone asked
    page = client.get(form["page_url"], headers=LOCAL_HEADERS)
    assert page.status_code == 200
    assert page.headers["content-type"] == "image/jpeg"
    assert page.headers["cache-control"] == "no-store"
    assert page.content == held
    with Image.open(io.BytesIO(page.content)) as picture:
        assert picture.width <= pages.PAGE_WIDTH
    pages.PAGES._remove(form["id"])
    again = client.get(form["page_url"], headers=LOCAL_HEADERS)  # made again from the scan
    assert again.status_code == 200 and pages.PAGES._pages[form["id"]][1] == again.content
    crop = client.get(form["fields"][0]["context_url"], headers=LOCAL_HEADERS)
    assert crop.headers["content-type"] == "image/png"

    api.save(form["id"])
    if retention == "delete_after_review":
        assert client.get(form["page_url"], headers=LOCAL_HEADERS).status_code == 404
        assert api.get(f"/api/forms/{form['id']}")["page_url"] is None
    else:
        client.delete(f"/api/batches/{batch}", headers=LOCAL_HEADERS)
    assert form["id"] not in pages.PAGES._pages
    pages.PAGES.put(form["id"], "late", b"a picture that was still being made")
    assert form["id"] not in pages.PAGES._pages


def test_the_page_cache_stays_within_its_limit_and_keeps_the_next_pages():
    cache = pages.PageCache(limit=30)
    for number in range(5):  # reading runs ahead; three fit
        cache.put(f"p{number}", "v", b"x" * 10, ahead=True)
    assert list(cache._pages) == ["p0", "p1", "p2"]
    assert cache.get("p0", "v") and cache.get("p0", "other") is None
    cache.put("p5", "v", b"x" * 10, ahead=True)  # takes the place of the page already looked at
    assert list(cache._pages) == ["p1", "p2", "p5"]
    cache.put("p3", "v", b"x" * 10)  # someone is looking at this one now
    assert list(cache._pages) == ["p1", "p2", "p3"]
    cache.drop(["p1"])
    assert cache.size == 20
    cache.put("huge", "v", b"x" * 31)
    assert cache.size == 20


def test_new_routes_need_the_access_token_and_this_computer(api, isolated_app, monkeypatch):
    client, _ = isolated_app
    batch = api.upload(1)
    form = api.forms(batch)[0]
    routes = [
        ("GET", f"/api/batches/{batch}/progress"), ("GET", f"/api/forms/{form}"), ("GET", f"/api/forms/{form}/page"),
        ("POST", f"/api/forms/{form}/decisions"), ("POST", f"/api/forms/{form}/undo"), ("POST", f"/api/batches/{batch}/repeat"),
    ]  # fmt: skip
    for method, url in routes:
        assert client.request(method, url, headers={"host": "attacker.example"}, json={}).status_code == 403
        assert client.request(method, url, headers={**LOCAL_HEADERS, "origin": "http://evil.example"}, json={}).status_code == 403
    monkeypatch.setenv("TALLY_ACCESS_TOKEN", "a-shared-token")
    for method, url in routes:
        assert client.request(method, url, headers=LOCAL_HEADERS, json={}).status_code == 401


def test_repeat_rule_without_a_reading_to_go_back_to():
    field = _field("f", FIELDS[0])
    repeated = saving.with_repeat(field, "Pantry day", True)
    assert json.loads(json.dumps(repeated["reading"])) == {
        "extracted": "Pantry dey", "normalized": "pantry dey", "tier": "check", "options": ["Pantry day", "Party day"],
    }  # fmt: skip
    assert saving.with_repeat(repeated, None, True) == {**field, "reading": None}
