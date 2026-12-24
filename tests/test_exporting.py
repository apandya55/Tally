from __future__ import annotations

import builtins
import csv
import io

import openpyxl
import pytest

from backend.exporting import build_table, to_csv, to_xlsx


def _sample_forms():
    return [
        {
            "id": "form1",
            "filename": "Form 1",
            "fields": [
                {"field_id": "email", "label": "Email\nAddress", "value": "ana@example.org", "status": "confirm", "confidence": 0.92},
                {"field_id": "zip", "label": "ZIP", "value": "02138", "status": "confirm", "confidence": 0.99},
                {"field_id": "phone1", "label": "Phone", "value": "+1 (617) 555-0192", "status": "correct", "confidence": 0.8},
                {"field_id": "phone2", "label": "Phone", "value": "617-555-0193", "status": "confirm", "confidence": 0.95},
                {"field_id": "date", "label": "Date", "value": "03/04/2026", "status": "confirm", "confidence": 0.95},
                {"field_id": "name", "label": "First Name", "value": "José Núñez", "status": "correct", "confidence": 0.5},
                {"field_id": "eq", "label": "Formula", "value": "=1+1", "status": "correct", "confidence": 0.5},
                {"field_id": "sp_eq", "label": "Spaced", "value": " =SUM(A1:A2)", "status": "correct", "confidence": 0.5},
                {"field_id": "plus", "label": "Plus", "value": "+", "status": "correct", "confidence": 0.5},
                {"field_id": "minus", "label": "Minus", "value": "-cmd", "status": "correct", "confidence": 0.5},
                {"field_id": "at", "label": "At", "value": "@evil", "status": "correct", "confidence": 0.5},
                {"field_id": "tab", "label": "Tab", "value": "\t=1", "status": "correct", "confidence": 0.5},
            ],
        }
    ]


def test_csv_utf8_bom_formula_safety_and_duplicate_labels():
    table = build_table(_sample_forms(), headings="labels", columns=None)
    assert "Phone" in table.keys
    assert "Phone (2)" in table.keys
    assert "Email Address" in table.keys
    assert "form_id" in table.keys
    assert "ZIP__status" in table.keys

    payload, media_type = to_csv(table, "labels")
    assert media_type == "text/csv; charset=utf-8"
    assert payload.startswith(b"\xef\xbb\xbf")

    rows = list(csv.DictReader(io.StringIO(payload.decode("utf-8-sig"))))
    assert len(rows) == 1
    row = rows[0]
    assert row["ZIP"] == "02138"
    assert row["Phone"] == "+1 (617) 555-0192"
    assert row["Phone (2)"] == "617-555-0193"
    assert row["Date"] == "03/04/2026"
    assert row["First Name"] == "José Núñez"
    assert row["Formula"] == "'=1+1"
    assert row["Spaced"] == "' =SUM(A1:A2)"
    assert row["Plus"] == "'+"
    assert row["Minus"] == "'-cmd"
    assert row["At"] == "'@evil"
    assert row["Tab"] == "'=1" or row["Tab"] == "'\t=1"


def test_answers_only_export_omits_metadata_columns():
    table = build_table(_sample_forms(), headings="labels", columns=None, include_meta=False)
    assert "form_id" not in table.keys
    assert "source_file" not in table.keys
    assert not any(key.endswith("__status") for key in table.keys)
    assert "Phone" in table.keys
    assert "Phone (2)" in table.keys

    xlsx_bytes, media_type = to_xlsx(table, include_meta=False)
    assert media_type == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    ws = wb.active
    assert ws.freeze_panes == "A2"
    assert ws.cell(1, 1).font.bold is True


def test_xlsx_preserves_text_types_for_zip_phone_date_and_formulas():
    table = build_table(_sample_forms(), headings="labels", columns=None, include_meta=True)
    xlsx_bytes, _ = to_xlsx(table, include_meta=True)
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    ws = wb.active
    assert ws.freeze_panes == "C2"
    headers = [ws.cell(1, col).value for col in range(1, ws.max_column + 1)]
    for col in range(1, ws.max_column + 1):
        assert ws.cell(1, col).font.bold is True
    for name, expected in [
        ("ZIP", "02138"),
        ("Phone", "+1 (617) 555-0192"),
        ("Date", "03/04/2026"),
        ("Formula", "=1+1"),
    ]:
        cell = ws.cell(2, headers.index(name) + 1)
        assert cell.value == expected
        assert cell.data_type == "s"
        assert cell.number_format == "@"


def test_xlsx_missing_openpyxl_raises_plain_english_error(monkeypatch):
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "openpyxl" or name.startswith("openpyxl."):
            raise ImportError("No module named openpyxl")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    table = build_table(_sample_forms(), headings="labels", columns=None)
    with pytest.raises(RuntimeError, match="openpyxl"):
        to_xlsx(table)
