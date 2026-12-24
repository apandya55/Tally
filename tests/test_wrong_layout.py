"""Picking the wrong form is the easiest mistake to make, so Tally has to recover from it."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.exporting import build_table, split_name

HEADERS = {"host": "localhost:8000"}
PANTRY = Path(__file__).resolve().parents[1] / "samples" / "quick_test_pantry.png"


def _upload(client, template_id):
    response = client.post(
        "/api/batches", headers=HEADERS, data={"template_id": template_id}, files={"files": ("a.png", PANTRY.read_bytes(), "image/png")}
    )
    assert response.status_code == 200
    return response.json()["id"]


def test_wrong_layout_is_matched_and_read_again(isolated_app):
    client, _ = isolated_app
    batch_id = _upload(client, "event_signin")
    before = client.get(f"/api/batches/{batch_id}", headers=HEADERS).json()
    assert before["forms"][0]["quality"]["alignment"]["ok"] is False

    match = client.get(f"/api/batches/{batch_id}/layout-match", headers=HEADERS).json()
    assert match == {"template_id": "pantry_intake"}
    changed = client.post(f"/api/batches/{batch_id}/layout", headers=HEADERS, json=match)
    assert changed.status_code == 200

    after = client.get(f"/api/batches/{batch_id}", headers=HEADERS).json()
    form = after["forms"][0]
    assert (after["status"], after["template_id"], after["processed_forms"], len(after["forms"])) == ("review", "pantry_intake", 1, 1)
    assert after["name"] != before["name"]
    assert form["quality"]["alignment"]["ok"] is True
    assert not any("aligned" in issue for issue in form["quality"]["issues"])
    assert "zip" in {field["type"] for field in form["fields"]}
    assert any(field["value"] for field in form["fields"])


def test_reviewed_answers_are_never_thrown_away(isolated_app):
    client, _ = isolated_app
    batch_id = _upload(client, "pantry_intake")
    field = client.get(f"/api/batches/{batch_id}", headers=HEADERS).json()["forms"][0]["fields"][0]
    token = client.post(f"/api/fields/{field['id']}/lock", headers=HEADERS, json={"reviewer": "local-user"}).json()["token"]
    headers = {**HEADERS, "X-Tally-Lock-Token": token, "X-Tally-Reviewer": "local-user"}
    assert client.post(f"/api/fields/{field['id']}/decision", headers=headers, json={"action": "correct", "value": "Kept"}).status_code == 200

    refused = client.post(f"/api/batches/{batch_id}/layout", headers=HEADERS, json={"template_id": "survey_8q"})
    assert refused.status_code == 409
    after = client.get(f"/api/batches/{batch_id}", headers=HEADERS).json()
    assert after["template_id"] == "pantry_intake"
    assert after["forms"][0]["fields"][0]["value"] == "Kept"
    assert client.post(f"/api/batches/{batch_id}/layout", headers=HEADERS, json={"template_id": "nope"}).status_code == 400


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        ("Ana Lopez", ("Ana", "Lopez")),
        ("Maria de la Cruz", ("Maria", "de la Cruz")),
        ("Lopez, Ana", ("Ana", "Lopez")),
        ("John Smith, Jr.", ("John", "Smith, Jr.")),
        ("Cher", ("Cher", "")),
        ("", ("", "")),
    ],
)
def test_split_name(written, expected):
    assert split_name(written) == expected


def _field(identity, label, value, kind="name"):
    return {"field_id": identity, "label": label, "value": value, "type": kind, "status": "confirm", "confidence": 0.9}


def test_name_columns_sit_beside_the_name_as_written():
    sheet = {"id": "f", "filename": "Form 1", "fields": [
        _field("n1", "Name (row 1)", "Ana Lopez"), _field("p1", "Phone (row 1)", "555-0100", "phone"),
        _field("n2", "Name (row 2)", "Bo Reyes"), _field("p2", "Phone (row 2)", "555-0101", "phone"),
    ]}
    options = {"headings": "labels", "columns": None, "include_meta": False}
    table = build_table([sheet], people=True, split_names=True, **options)
    assert table.keys == ["Name", "First Name", "Last Name", "Phone"]
    assert [row["Last Name"] for row in table.rows] == ["Lopez", "Reyes"]
    wide = build_table([sheet], split_names=True, **options)
    assert {"First Name (row 1)", "Last Name (row 2)"} <= set(wide.keys)


def test_separate_name_boxes_and_signatures_are_left_alone():
    form = {"id": "f", "filename": "Form 1", "fields": [
        _field("a", "First Name", "Ana"), _field("b", "Last Name", "Lopez"), _field("c", "Signature", "Ana Lopez"),
    ]}
    table = build_table([form], headings="labels", columns=None, include_meta=False, split_names=True)
    assert table.keys == ["First Name", "Last Name", "Signature"]
