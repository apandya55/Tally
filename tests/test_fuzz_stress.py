from __future__ import annotations

import concurrent.futures
import csv
import io
import zipfile

import fitz
import openpyxl
import pytest
from PIL import Image

from backend import storage
from backend.exporting import build_table, to_csv, to_xlsx
from backend.imaging import expand_upload
from eval.alignment import align_to_template, fields_outside
from eval.detect import deskew
from tests.conftest import LOCAL_HEADERS


def _png_bytes(width: int, height: int, color: tuple[int, int, int] = (255, 255, 255)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.parametrize(
    ("filename", "payload", "content_type"),
    [
        ("empty.pdf", b"", "application/pdf"),
        ("empty.png", b"", "image/png"),
        ("empty.jpg", b"", "image/jpeg"),
        ("garbage.pdf", b"%PDF-1.4\n%%corrupted garbage bytes\x00\xff", "application/pdf"),
        ("truncated.pdf", b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog", "application/pdf"),
        ("garbage.png", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRcorrupt", "image/png"),
        ("garbage.jpg", b"\xff\xd8\xff\xe0\x00\x10JFIFbroken", "image/jpeg"),
        ("garbage.webp", b"RIFF\x00\x00\x00\x00WEBPcorrupt", "image/webp"),
    ],
)
def test_malformed_and_zero_byte_uploads_return_400(isolated_app, filename, payload, content_type):
    client, _ = isolated_app
    response = client.post(
        "/api/batches",
        headers=LOCAL_HEADERS,
        data={"template_id": "pantry_intake"},
        files={"files": (filename, payload, content_type)},
    )
    assert response.status_code == 400, f"{filename}: got {response.status_code} {response.text}"


def test_extreme_aspect_ratio_pdf_and_png_do_not_crash():
    doc = fitz.open()
    page = doc.new_page(width=1, height=100000)
    page.draw_rect(fitz.Rect(0, 0, 1, 100000), color=(0, 0, 0))
    pdf_bytes = doc.tobytes()
    doc.close()
    pages = expand_upload("skinny.pdf", pdf_bytes)
    assert len(pages) == 1
    with Image.open(io.BytesIO(pages[0][1])) as im:
        assert max(im.size) <= 4096

    skinny_png = _png_bytes(1, 5000)
    with Image.open(io.BytesIO(skinny_png)) as im:
        result = deskew(im)
        assert result.size == (1, 5000)


def test_draft_template_rejects_extreme_and_corrupt_images_cleanly(isolated_app):
    client, _ = isolated_app
    for name, payload, ctype in [
        ("zero.png", b"", "image/png"),
        ("corrupt.png", b"not-an-image", "image/png"),
        ("skinny.png", _png_bytes(1, 5000), "image/png"),
    ]:
        r = client.post(
            "/api/templates/draft",
            headers=LOCAL_HEADERS,
            files={"file": (name, payload, ctype)},
        )
        assert r.status_code in {400, 422}, f"{name}: got {r.status_code} {r.text}"


@pytest.mark.parametrize("angle", [0, 45, 90, 135, 180, 270, 359])
def test_extreme_rotations_and_blank_pages_never_crash_alignment(angle):
    blank = Image.new("RGB", (600, 800), (255, 255, 255))
    rotated = blank.rotate(angle, expand=True, fillcolor=(240, 240, 240))
    res = align_to_template(rotated, "pantry_intake")
    assert res.ok is False

    tiny = Image.new("RGB", (4, 4), (0, 0, 0))
    res_tiny = align_to_template(tiny, "pantry_intake")
    assert res_tiny.ok is False


def test_fields_outside_handles_singular_matrix():
    singular = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]
    missing = fields_outside("pantry_intake", singular)
    assert isinstance(missing, list)
    assert len(missing) > 0


FORMULA_PAYLOADS = [
    ("cmd", "=CMD|' /C calc'!A0"),
    ("eq_add", "=1+1"),
    ("spaced_eq", " =SUM(A1:A2)"),
    ("plus_add", "+1+1"),
    ("plus_sub", "+1-2"),
    ("plus_paren", "+(1)"),
    ("plus_paren_digits", "+(1)6175550192"),
    ("minus_sub", "-1-1"),
    ("minus_paren", "-(1)"),
    ("minus_cmd", "-cmd|'/C calc'!A0"),
    ("at_sum", "@SUM(1,2)"),
    ("tab_eq", "\t=1+1"),
    ("crlf_eq", "\r\n=1+1"),
]


def test_csv_and_xlsx_neutralize_formula_injection_payloads():
    fields = [
        {"field_id": "phone_ok", "label": "Phone", "value": "+1 (617) 555-0192", "status": "confirm", "confidence": 0.99},
        *[
            {"field_id": fid, "label": fid, "value": val, "status": "correct", "confidence": 0.5}
            for fid, val in FORMULA_PAYLOADS
        ],
    ]
    forms = [{"id": "f1", "filename": "Form 1", "fields": fields}]
    table = build_table(forms, headings="labels", columns=None, include_meta=False)

    csv_bytes, _ = to_csv(table, "labels")
    row = next(csv.DictReader(io.StringIO(csv_bytes.decode("utf-8-sig"))))
    assert row["Phone"] == "+1 (617) 555-0192"
    for fid, raw_val in FORMULA_PAYLOADS:
        assert row[fid].startswith("'"), f"{fid} ({raw_val!r}) was not neutralized in CSV: {row[fid]!r}"

    xlsx_bytes, _ = to_xlsx(table, include_meta=False)
    assert zipfile.is_zipfile(io.BytesIO(xlsx_bytes))
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    ws = wb.active
    headers = [ws.cell(1, col).value for col in range(1, ws.max_column + 1)]
    for fid, raw_val in FORMULA_PAYLOADS:
        cell = ws.cell(2, headers.index(fid) + 1)
        assert cell.data_type == "s", f"{fid} must be stored as string"
        assert cell.number_format == "@", f"{fid} must use text number format"
        assert cell.quotePrefix is True, f"{fid} ({raw_val!r}) should set quotePrefix in XLSX"


def test_sqlite_wal_mode_and_concurrent_writes(isolated_app):
    with storage.db() as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        timeout = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    assert mode.lower() == "wal"
    assert timeout >= 30000

    def write_one(i: int) -> str:
        key = f"stress_{i}"
        with storage.db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO workspace_meta (key, value) VALUES (?, ?)",
                (key, f"val_{i}"),
            )
        return key

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        keys = list(pool.map(write_one, range(30)))

    with storage.db() as conn:
        count = conn.execute("SELECT COUNT(*) FROM workspace_meta WHERE key LIKE 'stress_%'").fetchone()[0]
    assert count == len(keys)


def test_static_asset_and_upload_limits(isolated_app):
    client, _ = isolated_app
    assert client.get("/_next/static/chunks/app.js.MAP", headers=LOCAL_HEADERS).status_code == 404
    assert client.get("/_next/static/../../backend/app.py", headers=LOCAL_HEADERS).status_code == 404

    r = client.post(
        "/api/batches",
        headers={**LOCAL_HEADERS, "content-length": str(200 * 1024 * 1024)},
        content=b"",
    )
    assert r.status_code == 413
