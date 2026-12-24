from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import openpyxl
from PIL import Image, ImageDraw

from tests.conftest import LOCAL_HEADERS

SAMPLE_IMAGE = Path(__file__).resolve().parents[1] / "samples" / "pantry_intake_easy_0042_0000.png"


def test_health_and_quick_test_sample(isolated_app):
    client, _ = isolated_app

    health = client.get("/api/health", headers=LOCAL_HEADERS)
    assert health.status_code == 200
    body = health.json()
    assert body["ok"] is True
    assert body["local_only"] is True
    assert body["network_calls"] == 0
    assert body["handwriting_model"] is True
    assert body["confidence_model"] is True
    assert body["missing_dependencies"] == []

    samples = client.get("/api/samples", headers=LOCAL_HEADERS)
    assert samples.status_code == 200
    batches = samples.json()["batches"]
    assert batches[0]["id"] == "01_quick_test_pantry"
    assert batches[0]["total_forms"] == 1


def test_full_batch_review_quick_check_export_and_cleanup(isolated_app):
    client, tmp = isolated_app

    # 1. Create a persistent batch (delete_after_review)
    res = client.post(
        "/api/batches",
        headers=LOCAL_HEADERS,
        data={"template_id": "pantry_intake", "batch_name": "Pilot test"},
        files={"files": ("scan.png", SAMPLE_IMAGE.read_bytes(), "image/png")},
    )
    assert res.status_code == 200
    batch_id = res.json()["id"]

    detail = client.get(f"/api/batches/{batch_id}", headers=LOCAL_HEADERS).json()
    assert detail["status"] == "review"
    form = detail["forms"][0]
    fields = form["fields"]
    assert fields

    # 2. Confirm glance-tier fields via quick check
    glance_ids = [f["id"] for f in fields if f["tier"] == "glance"]
    if glance_ids:
        qc = client.post(
            f"/api/batches/{batch_id}/confirm",
            headers=LOCAL_HEADERS,
            json={"field_ids": glance_ids},
        )
        assert qc.status_code == 200
        assert set(qc.json()["confirmed"]) == set(glance_ids)

    # 3. Review remaining fields one by one (exercise correct, blank, illegible, undo)
    detail = client.get(f"/api/batches/{batch_id}", headers=LOCAL_HEADERS).json()
    remaining = [f for f in detail["forms"][0]["fields"] if f["status"] == "pending"]
    assert remaining

    def lock_and_decide(field_id: str, action: str, value: str | None = None):
        lock = client.post(
            f"/api/fields/{field_id}/lock",
            headers=LOCAL_HEADERS,
            json={"reviewer": "local-user"},
        )
        assert lock.status_code == 200
        token = lock.json()["token"]
        dec = client.post(
            f"/api/fields/{field_id}/decision",
            headers={**LOCAL_HEADERS, "X-Tally-Lock-Token": token, "X-Tally-Reviewer": "local-user"},
            json={"action": action, "value": value},
        )
        assert dec.status_code == 200
        return dec.json()

    # Exercise undo on the first remaining field
    first = remaining[0]
    lock_and_decide(first["id"], "blank")
    undone = lock_and_decide(first["id"], "undo")
    assert undone["status"] == "pending"

    for idx, field in enumerate(remaining):
        if field["type"] == "checkbox":
            lock_and_decide(field["id"], "confirm", field["value"] or "unchecked")
        elif idx == 0:
            lock_and_decide(field["id"], "correct", "02138")
        elif idx == 1:
            lock_and_decide(field["id"], "blank")
        elif idx == 2:
            lock_and_decide(field["id"], "illegible")
        else:
            lock_and_decide(field["id"], "correct", "Test value")

    # Source scans should be deleted automatically once review completes
    assert not (tmp / "uploads" / batch_id).exists()

    # 4. Export default CSV, clean CSV, and clean XLSX
    csv_full = client.get(f"/api/batches/{batch_id}/export?format=csv&headings=labels", headers=LOCAL_HEADERS)
    assert csv_full.status_code == 200
    assert csv_full.content.startswith(b"\xef\xbb\xbf")
    full_rows = list(csv.DictReader(io.StringIO(csv_full.content.decode("utf-8-sig"))))
    assert len(full_rows) == 1
    assert "form_id" in full_rows[0]

    csv_clean = client.get(
        f"/api/batches/{batch_id}/export?format=csv&headings=labels&include_meta=false",
        headers=LOCAL_HEADERS,
    )
    assert csv_clean.status_code == 200
    clean_rows = list(csv.DictReader(io.StringIO(csv_clean.content.decode("utf-8-sig"))))
    assert len(clean_rows) == 1
    assert "form_id" not in clean_rows[0]
    assert not any(k.endswith("__status") for k in clean_rows[0])

    xlsx_clean = client.get(
        f"/api/batches/{batch_id}/export?format=xlsx&headings=labels&include_meta=false",
        headers=LOCAL_HEADERS,
    )
    assert xlsx_clean.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_clean.content))
    ws = wb.active
    assert ws.max_row == 2
    assert ws.freeze_panes == "A2"

    # 5. Delete batch and confirm receipt
    deleted = client.delete(f"/api/batches/{batch_id}", headers=LOCAL_HEADERS)
    assert deleted.status_code == 200
    assert deleted.json()["deletion_receipt"]["images_removed"] is True
    assert client.get(f"/api/batches/{batch_id}", headers=LOCAL_HEADERS).status_code == 404


def test_custom_layout_duplicate_labels(isolated_app):
    client, _ = isolated_app

    img = Image.new("RGB", (850, 1100), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.text((80, 100), "Community Volunteer Sign-in", fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    layout_cfg = {
        "title": "Duplicate Label Form",
        "quick_check": False,
        "fields": [
            {"label": "Phone", "type": "phone", "box": [0.1, 0.2, 0.3, 0.04]},
            {"label": "Phone", "type": "phone", "box": [0.5, 0.2, 0.3, 0.04]},
        ],
    }
    created = client.post(
        "/api/templates",
        headers=LOCAL_HEADERS,
        data={"layout": json.dumps(layout_cfg)},
        files={"file": ("blank.png", buf.getvalue(), "image/png")},
    )
    assert created.status_code == 201
    template_id = created.json()["id"]
    ids = [f["id"] for f in created.json()["fields"]]
    assert ids == ["phone", "phone_2"]

    deleted = client.delete(f"/api/templates/{template_id}", headers=LOCAL_HEADERS)
    assert deleted.status_code == 200
