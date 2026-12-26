"""Spreadsheet export: one row per form or per person, answers first, review metadata after."""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass
from typing import Any

from eval.layouts import slug, table_cells

_CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


@dataclass
class Table:
    keys: list[str]
    rows: list[dict[str, Any]]


def _clean_text(value: str) -> str:
    """Drop control characters that spreadsheets reject."""
    return _CONTROL_CHARACTERS.sub("", value or "")


def _is_formula_trigger(value: str) -> bool:
    """Whether a string could be interpreted as a formula by Excel, Sheets, or LibreOffice."""
    if not value:
        return False
    stripped = value.lstrip(" \t\r\n")
    if value[0] in "=@\t\r\n" or stripped.startswith(("=", "@")):
        return True
    if stripped and stripped[0] in "+-":
        # Allow genuine international phone numbers like "+1 (617) 555-0192" (must start with +,
        # followed immediately by a digit, contain only phone punctuation, and have 7-15 digits).
        if stripped[0] == "+" and re.fullmatch(r"\+\d[\d\s().-]*", stripped):
            digit_count = sum(ch.isdigit() for ch in stripped)
            if 7 <= digit_count <= 15:
                return False
        return True
    return False


def _csv_safe(value: Any) -> Any:
    """Stop a spreadsheet from running a CSV value as a formula. Phone numbers are unaffected."""
    if not isinstance(value, str) or not value:
        return value
    if _is_formula_trigger(value):
        return f"'{value}"
    return value


def has_people_rows(form: dict) -> bool:
    """Whether a form is a sheet with one person per line, such as a sign-in sheet."""
    return bool(table_cells([field["label"] for field in form["fields"]]))


def _written(field: dict) -> bool:
    if field["status"] == "illegible":
        return True
    value = (field["value"] or "").strip().lower()
    return bool(value) and value != "unchecked"


def split_people(forms: list[dict]) -> list[dict]:
    """Turn each sign-in sheet into one entry per filled line.

    Answers printed once on the page, such as the event and date, repeat on every line.
    Empty lines are dropped. A sheet nobody signed keeps one entry, so it is not lost.
    """
    entries: list[dict] = []
    for form in forms:
        fields = form["fields"]
        cells = table_cells([field["label"] for field in fields])
        if not cells:
            entries.append({**form, "sheet_row": ""})
            continue
        shared = [field for position, field in enumerate(fields) if position not in cells]
        taken = {field["field_id"] for field in shared}
        names: dict[tuple[str, int], tuple[str, str]] = {}  # (heading, repeat on the line): (column id, heading)
        repeats: dict[tuple[int, str], int] = {}
        lines: dict[int, dict[str, dict]] = {}
        for position, (row, heading) in cells.items():
            # Two cells on a line can share a heading. Each keeps its own column.
            repeat = repeats[row, heading.lower()] = repeats.get((row, heading.lower()), 0) + 1
            key = (heading.lower(), repeat)
            if key not in names:
                base = identity = slug(heading, "_", "column")
                suffix = 2
                while identity in taken:
                    identity = f"{base}_{suffix}"
                    suffix += 1
                taken.add(identity)
                names[key] = (identity, heading)
            identity, label = names[key]
            lines.setdefault(row, {})[identity] = {**fields[position], "field_id": identity, "label": label}
        order = [identity for identity, _ in names.values()]
        filled = {row: line for row, line in lines.items() if any(_written(cell) for cell in line.values())}
        for row in sorted(filled):
            line = [filled[row][identity] for identity in order if identity in filled[row]]
            entries.append({**form, "sheet_row": row, "fields": [*shared, *line]})
        if not filled:
            entries.append({**form, "sheet_row": "", "fields": shared})
    return entries


def people_count(forms: list[dict]) -> int:
    """How many filled lines the sign-in sheets in a batch hold."""
    return sum(1 for entry in split_people([form for form in forms if has_people_rows(form)]) if entry["sheet_row"])


_PART_OF_NAME = re.compile(r"\b(first|last|middle|given|family|surname|initials?|signature|signed)\b", re.I)
# "1: Name" and "Name (row 1)" are the same column once a sheet is split into people.
_ROW_MARK = re.compile(r"^#?\d{1,3}[.)]?: | \(row \d{1,3}\)$", re.I)


def split_name(value: str) -> tuple[str, str]:
    """First and last name. Everything after the first word is the last name unless a comma says otherwise."""
    name = " ".join((value or "").split())
    if "," in name:
        last, _, first = name.partition(",")
        if not re.fullmatch(r"\s*(jr|sr|ii|iii|iv)\.?\s*", first, re.I):
            return first.strip(), last.strip()
    first, _, last = name.partition(" ")
    return first, last


def _is_whole_name(field: dict) -> bool:
    kind = field.get("type") or field.get("field_type")
    return kind == "name" and not _PART_OF_NAME.search(field["label"])


def has_whole_names(form: dict) -> bool:
    return any(_is_whole_name(field) for field in form["fields"])


def add_name_parts(forms: list[dict]) -> list[dict]:
    """Follow each whole name with first and last name columns. The name as written stays."""
    result = []
    for form in forms:
        fields = []
        for field in form["fields"]:
            fields.append(field)
            if not _is_whole_name(field):
                continue
            label = " ".join(field["label"].split())
            row = _ROW_MARK.search(label)
            plain = _ROW_MARK.sub("", label)
            before = "" if plain.lower() in {"name", "full name"} else f"{plain}: "
            for part, text in zip(("First", "Last"), split_name(field["value"]), strict=True):
                heading = f"{before}{part} Name"
                if row:
                    heading = row[0] + heading if row.start() == 0 else heading + row[0]
                fields.append({**field, "field_id": f"{field['field_id']}__{part.lower()}", "label": heading, "value": text})
        result.append({**form, "fields": fields})
    return result


def _label_columns(forms: list[dict], *, include_meta: bool = True) -> dict[str, str]:
    """Readable headings, with a suffix when a label would overwrite another column."""
    columns: dict[str, str] = {}
    used = {"form_id", "source_file", "sheet_row"} if include_meta else set()
    for form in forms:
        for field in form["fields"]:
            key = field["field_id"]
            if key in columns:
                continue
            label = " ".join(_clean_text(field["label"]).split()) or key
            candidate, suffix = label, 2
            if include_meta:
                while {candidate, f"{candidate}__status", f"{candidate}__confidence"} & used:
                    candidate = f"{label} ({suffix})"
                    suffix += 1
                used.update({candidate, f"{candidate}__status", f"{candidate}__confidence"})
            else:
                while candidate in used:
                    candidate = f"{label} ({suffix})"
                    suffix += 1
                used.add(candidate)
            columns[key] = candidate
    return columns


def _mapped_columns(columns: str) -> dict[str, str]:
    """Explicit API mapping of field id to heading."""
    try:
        decoded = json.loads(columns)
    except ValueError as exc:
        raise ValueError("columns must be a JSON object") from exc
    if not isinstance(decoded, dict):
        raise ValueError("columns must be a JSON object")
    mapping: dict[str, str] = {}
    for raw_key, raw_value in decoded.items():
        if raw_value is None or not str(raw_value).strip():
            raise ValueError(f"Mapped column name for '{raw_key}' must not be empty")
        cleaned = _clean_text(" ".join(str(raw_value).split()))[:120]
        if not cleaned:
            raise ValueError(f"Mapped column name for '{raw_key}' must not be empty")
        mapping[str(raw_key)] = cleaned
    if len(set(mapping.values())) != len(mapping):
        raise ValueError("Mapped column names must be unique")
    return mapping


def _validate_final_headings(
    values: list[str], *, headings: str, include_meta: bool = True, people: bool = False
) -> list[str]:
    """Verify the complete output header set has no collisions."""
    if include_meta:
        sheet_row = ["sheet_row"] if people else []
        keys = ["form_id", "source_file", *sheet_row, *values, *(f"{key}__status" for key in values)]
        if headings == "ids":
            keys += [f"{key}__confidence" for key in values]
    else:
        keys = list(values)
    seen: set[str] = set()
    for key in keys:
        if key in seen:
            raise ValueError(f"Ambiguous column mapping: duplicate heading '{key}'")
        seen.add(key)
    return keys


def build_table(
    forms: list[dict],
    *,
    headings: str,
    columns: str | None,
    include_meta: bool = True,
    people: bool = False,
    split_names: bool = False,
) -> Table:
    """Lay out reviewed forms as a spreadsheet. people gives sign-in sheets one line per person."""
    people = people and any(has_people_rows(form) for form in forms)
    if people:
        forms = split_people(forms)
    if split_names:
        forms = add_name_parts(forms)
    names = (
        _mapped_columns(columns)
        if columns
        else _label_columns(forms, include_meta=include_meta)
        if headings == "labels"
        else {}
    )
    rows, values = [], []
    seen_targets: dict[str, str] = {}
    for form in forms:
        row = {"form_id": form["id"], "source_file": form["filename"]} if include_meta else {}
        if include_meta and people:
            row["sheet_row"] = form["sheet_row"]
        for field in form["fields"]:
            field_id = field["field_id"]
            key = _clean_text(names.get(field_id, field_id))
            previous = seen_targets.get(key)
            if previous is not None and previous != field_id:
                raise ValueError(f"Ambiguous column mapping: '{previous}' and '{field_id}' both map to '{key}'")
            seen_targets[key] = field_id
            if key not in values:
                values.append(key)
            row[key] = _clean_text(field["value"])
            if include_meta:
                row[f"{key}__status"] = field["status"]
                if headings == "ids":
                    row[f"{key}__confidence"] = round(float(field["confidence"]), 2)
        rows.append(row)
    keys = _validate_final_headings(values, headings=headings, include_meta=include_meta, people=people)
    return Table(keys, rows)


def to_csv(table: Table, headings: str) -> tuple[bytes, str]:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=table.keys)
    writer.writerow({key: _csv_safe(key) for key in table.keys})
    writer.writerows({key: _csv_safe(value) for key, value in row.items()} for row in table.rows)
    # Excel needs this mark for accents. API clients using ids just get UTF-8.
    return output.getvalue().encode("utf-8-sig" if headings == "labels" else "utf-8"), "text/csv; charset=utf-8"


def to_xlsx(table: Table, *, include_meta: bool = True) -> tuple[bytes, str]:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font
        from openpyxl.utils import get_column_letter
    except ImportError as exc:
        raise RuntimeError(
            "Excel export needs openpyxl. Re-run ./dev.sh to reinstall dependencies, or export CSV instead."
        ) from exc

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Tally export"
    header = {key: key for key in table.keys}
    header_font = Font(bold=True)
    for row_number, row in enumerate([header, *table.rows], 1):
        for column, key in enumerate(table.keys, 1):
            value = row.get(key, "")
            cell = sheet.cell(row_number, column, value if value != "" else None)
            if isinstance(value, str) and value:
                cell.data_type = "s"  # keep this text, even if it starts like a formula
                cell.number_format = "@"  # dont let Excel mess with ZIP codes or dates
                if _is_formula_trigger(value):
                    cell.quotePrefix = True  # extra safeguard if re-edited in Excel/Calc
            if row_number == 1:
                cell.font = header_font
    for column, key in enumerate(table.keys, 1):
        longest = max(len(str(row.get(key, ""))) for row in [header, *table.rows])
        sheet.column_dimensions[get_column_letter(column)].width = min(40, max(10, longest + 2))
    sheet.freeze_panes = ("D2" if "sheet_row" in table.keys[:3] else "C2") if include_meta else "A2"
    payload = io.BytesIO()
    workbook.save(payload)
    return payload.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
