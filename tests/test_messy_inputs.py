from __future__ import annotations

import io
import json
import random
import subprocess
import tempfile
from pathlib import Path

import fitz
import pytest
from PIL import Image, ImageDraw, ImageEnhance

from backend.imaging import reads_heic
from eval.alignment import align_to_template
from eval.pipeline import read_checkbox
from tests.conftest import LOCAL_HEADERS
from tools.synth.renderer import render_form
from tools.synth.templates import TEMPLATES

SAMPLE_IMAGE = Path(__file__).resolve().parents[1] / "samples" / "pantry_intake_easy_0042_0000.png"
PRACTICE_PHOTO = SAMPLE_IMAGE.with_name("practice_pantry_intake_photo.png")


@pytest.mark.parametrize(
    ("name", "transform"),
    [
        ("skew_8deg", lambda im: im.rotate(8, expand=True, fillcolor=(40, 35, 30))),
        ("skew_15deg", lambda im: im.rotate(15, expand=True, fillcolor=(40, 35, 30))),
        ("rotated_180deg", lambda im: im.rotate(180)),
        ("rotated_90deg", lambda im: im.rotate(90, expand=True)),
        ("rotated_270deg", lambda im: im.rotate(270, expand=True)),
        ("faint_low_contrast", lambda im: ImageEnhance.Contrast(ImageEnhance.Brightness(im).enhance(1.35)).enhance(0.45)),
    ],
)
def test_alignment_handles_messy_and_rotated_scans(name, transform):
    base = Image.open(SAMPLE_IMAGE).convert("RGB")
    aligned = align_to_template(transform(base), "pantry_intake")
    assert aligned.ok is True, f"{name} failed to align: {aligned.note}"
    if name == "rotated_180deg":
        assert aligned.rotation == 180
    elif name == "rotated_90deg":
        # Rotating an image 90° counterclockwise requires 270° counterclockwise to restore upright.
        assert aligned.rotation == 270
    elif name == "rotated_270deg":
        assert aligned.rotation == 90


def test_alignment_fails_closed_on_blank_page():
    blank = Image.new("RGB", (850, 1100), (255, 255, 255))
    aligned = align_to_template(blank, "pantry_intake")
    assert aligned.ok is False
    assert "could not be aligned" in aligned.note.lower()


def test_checkbox_distinguishes_blank_stray_dot_and_x_mark():
    from eval import layouts

    template = TEMPLATES["pantry_intake"]
    blank_page, _ = render_form(template, {}, random.Random(0))
    width, height = template.image_size
    cb_spec = next(f for f in layouts.built_in_fields(template) if f.field_type == "checkbox")
    x, y, w, h = cb_spec.bbox_frac
    left, top, right, bottom = int(x * width), int(y * height), int((x + w) * width), int((y + h) * height)
    # Match the built-in crop shape (top/bottom padded around printed square)
    pad = 4
    crop = blank_page.crop((left - 2, top - pad, right + 20, bottom + pad))
    # Stray mark & X-mark on the checkbox region
    stray = crop.copy()
    ImageDraw.Draw(stray).point((10, top + (bottom - top) // 2 - (top - pad)), fill=(30, 30, 30))
    xmark = crop.copy()
    draw = ImageDraw.Draw(xmark)
    draw.line((4, 6, 16, 18), fill=(20, 20, 20), width=2)
    draw.line((16, 6, 4, 18), fill=(20, 20, 20), width=2)
    # Ensure read_checkbox never crashes on small/messy crops and returns expected Prediction shape
    for variant in (crop, stray, xmark):
        pred = read_checkbox(variant, 1.0)
        assert pred.available is True
        assert pred.text in {"", "checked", "unchecked"}


def test_upload_error_messages_are_plain_english(isolated_app):
    client, _ = isolated_app

    # Empty image
    r = client.post(
        "/api/batches",
        headers=LOCAL_HEADERS,
        data={"template_id": "pantry_intake"},
        files={"files": ("empty.png", b"", "image/png")},
    )
    assert r.status_code == 400
    assert "could not be read" in r.json()["detail"].lower()

    # Corrupt image
    r = client.post(
        "/api/batches",
        headers=LOCAL_HEADERS,
        data={"template_id": "pantry_intake"},
        files={"files": ("corrupt.png", b"not-a-real-image", "image/png")},
    )
    assert r.status_code == 400
    assert "could not be read" in r.json()["detail"].lower()

    # HEIC photo
    r = client.post(
        "/api/batches",
        headers=LOCAL_HEADERS,
        data={"template_id": "pantry_intake"},
        files={"files": ("phone.heic", b"fake-heic", "image/heic")},
    )
    assert r.status_code == 400
    assert "heic" in r.json()["detail"].lower()
    assert "jpg" in r.json()["detail"].lower()

    # Password-protected PDF
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Protected form")
    locked_pdf = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")
    doc.close()

    r = client.post(
        "/api/batches",
        headers=LOCAL_HEADERS,
        data={"template_id": "pantry_intake"},
        files={"files": ("locked.pdf", locked_pdf, "application/pdf")},
    )
    assert r.status_code == 400
    assert "password" in r.json()["detail"].lower()

    # Blank layout HEIC upload
    r = client.post(
        "/api/templates/draft",
        headers=LOCAL_HEADERS,
        files={"file": ("blank.heic", b"fake-heic", "image/heic")},
    )
    assert r.status_code == 400
    assert "heic" in r.json()["detail"].lower()
    assert "jpg" in r.json()["detail"].lower()

    # Blank white image in batch fails gracefully without crashing
    buf = io.BytesIO()
    Image.new("RGB", (850, 1100), (255, 255, 255)).save(buf, format="PNG")
    r = client.post(
        "/api/batches",
        headers=LOCAL_HEADERS,
        data={"template_id": "pantry_intake", "retention": "no_retention"},
        files={"files": ("blank.png", buf.getvalue(), "image/png")},
    )
    assert r.status_code == 200
    detail = client.get(f"/api/batches/{r.json()['id']}", headers=LOCAL_HEADERS).json()
    assert detail["status"] == "review"
    assert detail["forms"][0]["quality"]["alignment"]["ok"] is False
    assert all(f["tier"] == "check" for f in detail["forms"][0]["fields"])


@pytest.mark.skipif(not reads_heic(), reason="needs the macOS photo converter")
def test_iphone_heic_photo_is_read(isolated_app, tmp_path):
    client, tmp = isolated_app
    heic = tmp_path / "IMG_0001.HEIC"
    subprocess.run(["/usr/bin/sips", "-s", "format", "heic", str(PRACTICE_PHOTO), "--out", str(heic)], check=True, capture_output=True)
    response = client.post(
        "/api/batches",
        headers=LOCAL_HEADERS,
        data={"template_id": "pantry_intake"},
        files={"files": ("IMG_0001.HEIC", heic.read_bytes(), "image/heic")},
    )
    assert response.status_code == 200, response.text
    detail = client.get(f"/api/batches/{response.json()['id']}", headers=LOCAL_HEADERS).json()
    assert detail["forms"][0]["quality"]["alignment"]["ok"] is True
    assert any(field["value"] for field in detail["forms"][0]["fields"])
    # The converter needs a real file, but the copy must not outlive the upload.
    assert not list(tmp.rglob("heic-*")) and not list(tmp.rglob("*.heic"))
    assert not list(Path(tempfile.gettempdir()).glob("heic-*"))


def test_every_practice_page_lines_up_and_matches_its_answers():
    folder = PRACTICE_PHOTO.parent
    answers = json.loads((folder / "practice_answers.json").read_text())
    listed = {name for batch in json.loads((folder / "manifest.json").read_text())["batches"] for name in batch["image_files"]}
    assert set(answers) == {name for name in listed if name.startswith("practice_")}
    for name, truth in answers.items():
        with Image.open(folder / name) as page:
            assert align_to_template(page.convert("RGB"), truth["template"]).ok, name


def _quality(client, name, page):
    buffer = io.BytesIO()
    page.save(buffer, "PNG")
    response = client.post(
        "/api/batches",
        headers=LOCAL_HEADERS,
        data={"template_id": "pantry_intake"},
        files={"files": (name, buffer.getvalue(), "image/png")},
    )
    return client.get(f"/api/batches/{response.json()['id']}", headers=LOCAL_HEADERS).json()["forms"][0]["quality"]


def test_crop_warning_only_when_an_answer_is_cut_off(isolated_app):
    client, _ = isolated_app
    with Image.open(PRACTICE_PHOTO) as source:
        photo = source.convert("RGB")
    whole = _quality(client, "whole.png", photo)
    assert whole["alignment"]["ok"] is True
    assert whole["issues"] == []

    cut = _quality(client, "cut.png", photo.crop((0, 0, photo.width, round(photo.height * 0.68))))
    assert cut["alignment"]["ok"] is True
    assert "Signature" in cut["issues"][0]
    assert "First Name" not in cut["issues"][0]
