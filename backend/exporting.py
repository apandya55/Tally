"""Spreadsheet export: one row per form, answers first, review metadata after."""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass
from typing import Any

_CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


@dataclass
class Table:
    keys: list[str]
    rows: list[dict[str, Any]]


def _clean_text(value: str) -> str:
    """Drop control characters that spreadsheets reject."""
    return _CONTROL_CHARACTERS.sub("", value or "")


def _csv_safe(value: Any) -> Any:
    """Stop a spreadsheet from running a CSV value as a formula. Phone numbers are unaffected."""
    if not isinstance(value, str) or not value:
        return value
    if value[0] in "=@\t\r" or (value[0] in "+-" and not re.fullmatch(r"[+-][\d\s().-]*", value)):
        return f"'{value}"
    return value


def _label_columns(forms: list[dict]) -> dict[str, str]:
    """Readable headings, with a suffix when a label would overwrite another column."""
    columns: dict[str, str] = {}
    used = {"form_id", "source_file"}
    for form in forms:
        for field in form["fields"]:
            key = field["field_id"]
            if key in columns:
                continue
            label = _clean_text(field["label"]).strip() or key
            candidate, suffix = label, 2
            while {candidate, f"{candidate}__status", f"{candidate}__confidence"} & used:
                candidate = f"{label} ({suffix})"
                suffix += 1
            columns[key] = candidate
            used.update({candidate, f"{candidate}__status", f"{candidate}__confidence"})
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


def _validate_final_headings(values: list[str], *, headings: str) -> list[str]:
    """Verify the complete output header set has no collisions."""
    keys = ["form_id", "source_file", *values, *(f"{key}__status" for key in values)]
    if headings == "ids":
        keys += [f"{key}__confidence" for key in values]
    seen: set[str] = set()
    for key in keys:
        if key in seen:
            raise ValueError(f"Ambiguous column mapping: duplicate heading '{key}'")
        seen.add(key)
    return keys


def build_table(forms: list[dict], *, headings: str, columns: str | None) -> Table:
    names = _mapped_columns(columns) if columns else _label_columns(forms) if headings == "labels" else {}
    rows, values = [], []
    seen_targets: dict[str, str] = {}
    for form in forms:
        row = {"form_id": form["id"], "source_file": form["filename"]}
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
            row[f"{key}__status"] = field["status"]
            if headings == "ids":
                row[f"{key}__confidence"] = round(float(field["confidence"]), 2)
        rows.append(row)
    keys = _validate_final_headings(values, headings=headings)
    return Table(keys, rows)


def to_csv(table: Table, headings: str) -> tuple[bytes, str]:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=table.keys)
    writer.writerow({key: _csv_safe(key) for key in table.keys})
    writer.writerows({key: _csv_safe(value) for key, value in row.items()} for row in table.rows)
    # Excel needs this mark for accents. API clients using ids just get UTF-8.
    return output.getvalue().encode("utf-8-sig" if headings == "labels" else "utf-8"), "text/csv; charset=utf-8"


def to_xlsx(table: Table) -> tuple[bytes, str]:
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Tally export"
    header = {key: key for key in table.keys}
    for row_number, row in enumerate([header, *table.rows], 1):
        for column, key in enumerate(table.keys, 1):
            value = row.get(key, "")
            cell = sheet.cell(row_number, column, value if value != "" else None)
            if isinstance(value, str) and value:
                cell.data_type = "s"  # keep this text, even if it starts like a formula
                cell.number_format = "@"  # dont let Excel mess with ZIP codes or dates
    for column, key in enumerate(table.keys, 1):
        longest = max(len(str(row.get(key, ""))) for row in [header, *table.rows])
        sheet.column_dimensions[get_column_letter(column)].width = min(40, max(10, longest + 2))
    sheet.freeze_panes = "C2"
    payload = io.BytesIO()
    workbook.save(payload)
    return payload.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
