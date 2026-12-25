"""Sign-in sheets: many people on one page, one spreadsheet line for each."""

from __future__ import annotations

import csv
import io
import json

import fitz
import openpyxl
import pytest

from backend.exporting import build_table, to_csv, to_xlsx
from eval.layouts import table_cells
from tests.conftest import LOCAL_HEADERS


def _field(field_id, label, value="", status=None):
    return {"field_id": field_id, "label": label, "value": value, "status": status or ("confirm" if value else "blank"), "confidence": 0.9}


def _sheet(form_id="form1"):
    return {
        "id": form_id,
        "filename": "Form 1",
        "fields": [
            _field("event", "Event", "Saturday pantry"),
            _field("date", "Date", "12/19/2026"),
            _field("name_row_1", "Name (row 1)", "Ana Ruiz"),
            _field("zip_row_1", "ZIP (row 1)", "02138"),
            _field("name_row_2", "Name (row 2)"),
            _field("zip_row_2", "ZIP (row 2)"),
            _field("name_row_3", "Name (row 3)", status="illegible"),
            _field("zip_row_3", "ZIP (row 3)"),
            _field("name_row_10", "Name (row 10)", "Lee Park"),
            _field("zip_row_10", "ZIP (row 10)", "27701"),
        ],
    }


def test_table_cells_finds_people_and_ignores_numbered_questions():
    assert table_cells(["Date", "Name (row 1)", "Name (row 2)"]) == {1: (1, "Name"), 2: (2, "Name")}
    assert table_cells(["1: Name", "1: Phone", "2.: Name", "#3: Name"]) == {0: (1, "Name"), 2: (2, "Name"), 3: (3, "Name")}
    assert table_cells(["1: How often do you visit?", "2: Do you have children?"]) == {}
    assert table_cells(["Q1: How often?", "Monday: Hours", "Name (row 1)"]) == {}


def test_each_person_gets_a_line_with_the_event_and_date():
    table = build_table([_sheet()], headings="labels", columns=None, include_meta=False, people=True)
    assert table.keys == ["Event", "Date", "Name", "ZIP"]
    assert [(row["Event"], row["Name"], row["ZIP"]) for row in table.rows] == [
        ("Saturday pantry", "Ana Ruiz", "02138"),
        ("Saturday pantry", "", ""),  # someone signed line 3, but nobody could read it
        ("Saturday pantry", "Lee Park", "27701"),
    ]


def test_line_numbers_point_back_to_the_paper():
    table = build_table([_sheet()], headings="labels", columns=None, people=True)
    assert table.keys[:3] == ["form_id", "source_file", "sheet_row"]
    assert [row["sheet_row"] for row in table.rows] == [1, 3, 10]
    assert table.rows[1]["Name__status"] == "illegible"
    sheet = openpyxl.load_workbook(io.BytesIO(to_xlsx(table)[0])).active
    assert sheet.freeze_panes == "D2"
    assert sheet.max_row == 4


def test_the_default_export_is_still_one_line_per_form():
    table = build_table([_sheet()], headings="ids", columns=None)
    assert len(table.rows) == 1
    assert "sheet_row" not in table.keys
    assert table.rows[0]["name_row_10"] == "Lee Park"


def test_a_sheet_nobody_signed_is_kept():
    empty = {"id": "f", "filename": "Form 1", "fields": [_field("date", "Date", "12/19/2026"), _field("a", "Name (row 1)"), _field("b", "Name (row 2)")]}
    table = build_table([empty], headings="labels", columns=None, people=True)
    assert [(row["Date"], row["sheet_row"]) for row in table.rows] == [("12/19/2026", "")]


def test_repeated_headings_on_a_line_never_overwrite_each_other():
    form = {
        "id": "f",
        "filename": "Form 1",
        "fields": [
            _field("date", "Date", "12/19/2026"),
            *(_field(f"{kind}_{row}", f"{label} (row {row})", f"{kind}{row}") for row in (1, 2) for kind, label in (("home", "Phone"), ("cell", "Phone"), ("day", "Date"))),
        ],
    }
    for headings in ("labels", "ids"):
        table = build_table([form], headings=headings, columns=None, include_meta=False, people=True)
        assert len(table.keys) == 4
        assert [sorted(row.values()) for row in table.rows] == [["12/19/2026", "cell1", "day1", "home1"], ["12/19/2026", "cell2", "day2", "home2"]]


def test_unticked_boxes_alone_do_not_make_a_person():
    form = {
        "id": "f",
        "filename": "Form 1",
        "fields": [
            _field("n1", "Name (row 1)", "Ana"),
            _field("v1", "First visit (row 1)", "checked"),
            _field("n2", "Name (row 2)"),
            _field("v2", "First visit (row 2)", "unchecked"),
        ],
    }
    assert len(build_table([form], headings="labels", columns=None, people=True).rows) == 1


def test_formulas_stay_escaped_on_every_line():
    sheet = _sheet()
    sheet["fields"][2]["value"] = "=1+1"
    text = to_csv(build_table([sheet], headings="labels", columns=None, people=True), "labels")[0].decode("utf-8-sig")
    assert next(csv.DictReader(io.StringIO(text)))["Name"] == "'=1+1"


ROWS, SIGNED = 12, (1, 2, 5)
LEFT_EMPTY = ("Email", 5)  # one person gave no email
COLUMNS = [("Name", 170), ("Phone", 120), ("Email", 160), ("ZIP", 62)]


def _sign_in_page(signed=()) -> bytes:
    """A ruled sign-in sheet like the ones people make in Word, as a PDF."""
    document = fitz.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((50, 60), "Volunteer Sign-In Sheet", fontsize=18)
    page.insert_text((50, 90), "Please print clearly. Thank you for helping today.", fontsize=11)
    top, height = 130, 40
    for line in range(ROWS + 2):
        page.draw_line((50, top + line * height), (562, top + line * height), width=1)
    x = 50
    for heading, width in COLUMNS:
        page.draw_line((x, top), (x, top + (ROWS + 1) * height), width=1)
        page.insert_text((x + 6, top + 25), heading, fontsize=12)
        x += width
    page.draw_line((562, top), (562, top + (ROWS + 1) * height), width=1)
    for row in signed:
        x = 50
        for text, (heading, width) in zip(("Ana Ruiz", "9195550142", "ana@example.org", "27701"), COLUMNS, strict=True):
            text = "" if (heading, row) == LEFT_EMPTY else text
            page.insert_text((x + 6, top + row * height + 27), text, fontsize=13, fontname="heit")
            x += width
    data = document.tobytes()
    document.close()
    return data


@pytest.fixture()
def sheet_layout(isolated_app):
    client, _ = isolated_app
    draft = client.post("/api/templates/draft", headers=LOCAL_HEADERS, files={"file": ("blank.pdf", _sign_in_page(), "application/pdf")})
    assert draft.status_code == 200
    created = client.post(
        "/api/templates",
        headers=LOCAL_HEADERS,
        data={"layout": json.dumps({"title": "Volunteer sign-in", "quick_check": False, "fields": draft.json()["fields"]})},
        files={"file": ("blank.pdf", _sign_in_page(), "application/pdf")},
    )
    assert created.status_code == 201
    return client, created.json()


def test_a_scanned_sign_in_sheet_becomes_one_line_per_person(sheet_layout):
    client, layout = sheet_layout
    assert len(layout["fields"]) == ROWS * len(COLUMNS)

    batch = client.post(
        "/api/batches",
        headers=LOCAL_HEADERS,
        data={"template_id": layout["id"], "batch_name": "Saturday"},
        files={"files": ("scan.pdf", _sign_in_page(SIGNED), "application/pdf")},
    ).json()["id"]
    detail = client.get(f"/api/batches/{batch}", headers=LOCAL_HEADERS).json()
    assert detail["status"] == "review"
    assert detail["people_rows"] is True

    # Empty cells are approved with the sheet. Every written cell needs its own check.
    fields = detail["forms"][0]["fields"]
    together = [field for field in fields if field["tier"] == "glance"]
    assert {field["label"] for field in together} == {
        f"{heading} (row {row})" for heading, _ in COLUMNS for row in range(1, ROWS + 1) if row not in SIGNED or (heading, row) == LEFT_EMPTY
    }
    done = client.post(f"/api/batches/{batch}/confirm", headers=LOCAL_HEADERS, json={"field_ids": [field["id"] for field in fields]})
    assert len(done.json()["confirmed"]) == len(together)

    for field in fields:
        if field["tier"] == "glance":
            continue
        token = client.post(f"/api/fields/{field['id']}/lock", headers=LOCAL_HEADERS, json={"reviewer": "local-user"}).json()["token"]
        saved = client.post(
            f"/api/fields/{field['id']}/decision",
            headers={**LOCAL_HEADERS, "X-Tally-Lock-Token": token, "X-Tally-Reviewer": "local-user"},
            json={"action": "correct", "value": f"typed {field['label']}"},
        )
        assert saved.status_code == 200

    finished = client.get(f"/api/batches/{batch}", headers=LOCAL_HEADERS).json()
    assert detail["people_count"] is None  # not known until the review is done
    assert finished["people_count"] == len(SIGNED)

    url = f"/api/batches/{batch}/export?format=csv&headings=labels&include_meta=false"
    people = list(csv.DictReader(io.StringIO(client.get(f"{url}&people=true", headers=LOCAL_HEADERS).content.decode("utf-8-sig"))))
    assert [row["Name"] for row in people] == [f"typed Name (row {row})" for row in SIGNED]
    assert list(people[0]) == [heading for heading, _ in COLUMNS]
    whole = list(csv.DictReader(io.StringIO(client.get(url, headers=LOCAL_HEADERS).content.decode("utf-8-sig"))))
    assert len(whole) == 1


def _state_style_page() -> bytes:
    """Headings stacked in two rows, and each numbered person has a name over a county.

    The same structure as North Carolina's TEFAP-3 mobile distribution sheet.
    """
    document = fitz.open()
    page = document.new_page(width=792, height=612)
    page.insert_text((280, 36), "Sign-In Sheet for Mobile Distribution", fontsize=13)
    top, split, first, height, people = 66, 84, 118, 56, 8
    bottom = first + people * height
    x = [46, 56, 99, 270, 291, 311, 360, 409, 453, 560]

    def line(*points, width=0.8):
        page.draw_line(points[:2], points[2:], width=width)

    def text(left, y, words, size=7):
        page.insert_text((left, y), words, fontsize=size, fontname="hebo")

    for edge in (x[0], x[-1]):
        line(edge, top, edge, bottom)
    for edge in (x[3], x[5], x[7], x[8]):
        line(edge, top, edge, bottom)
    line(x[4], split, x[4], bottom)
    line(x[6], top, x[6], split)
    line(x[6], first, x[6], bottom)
    for edge in (x[1], x[2]):
        line(edge, first, edge, bottom)
    line(x[0], top, x[-1], top)
    line(x[3], split, x[7], split)
    text(105, 80, "Date:")
    line(128, 80, 200, 80)
    text(112, 104, "Household Name")
    text(284, 78, "FNS")
    text(274, 104, "Yes")
    text(297, 104, "No")
    text(322, 74, "Monthly", 6)
    text(322, 81, "Income", 6)
    text(371, 74, "Weekly", 6)
    text(371, 81, "Income", 6)
    text(316, 96, "If you do not receive FNS", 6)
    text(316, 104, "benefits, enter an income", 6)
    text(415, 92, "Number in", 6)
    text(415, 100, "Household", 6)
    text(478, 96, "Staff Signature")
    for person in range(people + 1):
        line(x[0], first + person * height, x[-1], first + person * height, width=1.4)
    for person in range(people):
        y = first + person * height
        line(x[1], y + height / 2, x[3], y + height / 2)
        text(49, y + 30, str(person + 1), 6)
        text(68, y + 25, "Name", 6)
        text(66, y + 53, "County", 6)
    data = document.tobytes()
    document.close()
    return data


def test_stacked_headings_and_stacked_answers_stay_with_their_person():
    from backend.forms import read_blank

    labels = [field["label"] for field in read_blank("sheet.pdf", _state_style_page())["fields"]]
    cells = table_cells(labels)
    columns = {"Name", "County", "FNS Yes", "FNS No", "Monthly Income", "Weekly Income", "Number in Household", "Staff Signature"}
    assert {column for _, column in cells.values()} == columns
    assert sorted(cells.values()) == sorted((row, column) for row in range(1, 9) for column in columns)
    assert [label for position, label in enumerate(labels) if position not in cells] == ["Date"]


def test_a_boxed_form_for_one_person_is_not_split_into_people():
    from backend.forms import read_blank

    document = fitz.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((60, 60), "Volunteer details and emergency contact", fontsize=14)
    for section in range(2):
        for row, label in enumerate(("Name", "Phone")):
            y = 100 + section * 120 + row * 34
            page.draw_rect(fitz.Rect(60, y, 170, y + 34))
            page.draw_rect(fitz.Rect(170, y, 540, y + 34))
            page.insert_text((70, y + 22), label, fontsize=11)
    data = document.tobytes()
    document.close()
    labels = [field["label"] for field in read_blank("form.pdf", data)["fields"]]
    assert labels == ["Name", "Phone", "Name", "Phone"]
    assert table_cells(labels) == {}
