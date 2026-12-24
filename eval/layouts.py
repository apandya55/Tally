"""Form layouts: the three built-in ones, plus any form a person adds.

A layout is a blank page to align scans against and a box for each answer. Built-in
layouts are code. Added ones are folders in the data directory:

    layouts/<id>/blank.png     the unfilled page
    layouts/<id>/layout.json   title, quick_check, and fields

layout.json can be edited by hand; changes are picked up on the next request.
"""

from __future__ import annotations

import io
import json
import math
import os
import re
import shutil
import tempfile
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from tools.synth.templates import TEMPLATES, FieldSpec, FormTemplate

ROOT = Path(__file__).resolve().parents[1]
LAYOUT_DIR = Path(os.environ.get("TALLY_DATA_DIR", ROOT / ".tally-data")) / "layouts"

# Match scans at this many pixels along the long side, no matter the paper size.
# Built-in layouts are 850x1100, so the thresholds still work.
LONG_SIDE = 1100
BLANK_SCALE = 2  # blanks are stored sharper than they are matched
MAX_FIELDS = 200

FIELD_TYPES = {
    "free_text": "Text",
    "name": "Name",
    "address": "Address",
    "email": "Email",
    "integer": "Count",
    "digits": "Number or ID",
    "date": "Date",
    "phone": "Phone",
    "zip": "ZIP code",
    "checkbox": "Checkbox",
}

_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,59}")
_FIELD_ID = re.compile(r"[a-z0-9][a-z0-9_]{0,59}")


# How detect.py names the cells of a table: "Phone (row 3)", or "3: Phone" when the
# rows are numbered on the paper.
_CELL = re.compile(r"(?P<column>.+?) \(row (?P<row>\d{1,3})\)|#?(?P<number>\d{1,3})[.)]?: (?P<heading>.+)", re.I)


def table_cells(labels: list[str]) -> dict[int, tuple[int, str]]:
    """Which fields belong to a table with one person per line, by position in the list.

    Maps a field's position to (row on the page, column heading). Empty unless at least
    one heading repeats on two rows, so numbered questions are not mistaken for people.
    """
    cells: dict[int, tuple[int, str]] = {}
    for position, label in enumerate(labels):
        found = _CELL.fullmatch(" ".join(str(label or "").split()))
        if found:
            row, column = found["row"] or found["number"], found["column"] or found["heading"]
            cells[position] = (int(row), column.strip())
    rows_by_column: dict[str, set[int]] = {}
    for row, column in cells.values():
        rows_by_column.setdefault(column.lower(), set()).add(row)
    repeated = {column for column, rows in rows_by_column.items() if len(rows) > 1}
    return {position: cell for position, cell in cells.items() if cell[1].lower() in repeated}


class LayoutError(ValueError):
    """A layout that cannot be used, with a message a person can act on."""


@dataclass
class CustomLayout(FormTemplate):
    folder: Path = Path()
    # Quick check was only tuned on built-in layouts, so custom ones have to opt in.
    quick_check: bool = False
    _blank: Image.Image | None = field(default=None, repr=False)

    def blank(self, size: tuple[int, int]) -> np.ndarray:
        """The unfilled page as grayscale at the given size."""
        if self._blank is None:
            with Image.open(self.folder / "blank.png") as image:
                self._blank = image.convert("L")
        return np.asarray(self._blank.resize(size, Image.Resampling.LANCZOS))


def plain(value: Any, limit: int) -> str:
    return " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(value or "")).split())[:limit].strip()


def slug(text: str, separator: str, fallback: str) -> str:
    joined = re.sub(r"[^a-z0-9]+", separator, text.lower()).strip(separator)
    return joined[:40].strip(separator) or fallback


def clean_config(config: Any) -> dict[str, Any]:
    """Validate a layout and return exactly what is stored."""
    if not isinstance(config, dict):
        raise LayoutError("The layout must be a JSON object.")
    title = plain(config.get("title"), 80)
    if not title:
        raise LayoutError("Name the layout.")
    rows = config.get("fields")
    if not isinstance(rows, list) or not rows:
        raise LayoutError("Add at least one field.")
    if len(rows) > MAX_FIELDS:
        raise LayoutError(f"A layout can have at most {MAX_FIELDS} fields.")
    used, fields = set(), []
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise LayoutError(f"Field {number} must be a JSON object.")
        label = plain(row.get("label"), 120)
        if not label:
            raise LayoutError(f"Name field {number}.")
        kind = row.get("type", "free_text")
        if kind not in FIELD_TYPES:
            raise LayoutError(f"{label}: choose a type from {', '.join(FIELD_TYPES)}.")
        box = row.get("box")
        if (
            not isinstance(box, (list, tuple))
            or len(box) != 4
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in box)
        ):
            raise LayoutError(f"{label}: the box must be four numbers: left, top, width, height.")
        x, y, w, h = (float(v) for v in box)
        if x < -1e-6 or y < -1e-6 or w < 0.004 or h < 0.004 or x + w > 1 + 1e-6 or y + h > 1 + 1e-6:
            raise LayoutError(f"{label}: keep the box on the page, using fractions from 0 to 1.")
        identity = row.get("id") or slug(label, "_", f"field_{number}")
        if not isinstance(identity, str) or not _FIELD_ID.fullmatch(identity):
            raise LayoutError(f"{label}: the id can use lowercase letters, numbers, and underscores.")
        if identity in used:
            if row.get("id"):
                raise LayoutError(f"{label}: another field already uses the id {identity}.")
            suffix = 2
            while f"{identity}_{suffix}" in used:
                suffix += 1
            identity = f"{identity}_{suffix}"
        used.add(identity)
        fields.append(
            {"id": identity, "label": label, "type": kind, "box": [round(max(0.0, v), 5) for v in (x, y, w, h)]}
        )
    return {"title": title, "quick_check": config.get("quick_check") is True, "fields": fields}


def normalize_blank(image: Image.Image) -> Image.Image:
    """Scale a blank page to the size layouts are stored at."""
    image = image.convert("RGB")
    ratio = LONG_SIDE * BLANK_SCALE / max(image.size)
    size = tuple(max(1, round(side / BLANK_SCALE * ratio)) * BLANK_SCALE for side in image.size)
    if min(size) < LONG_SIDE * BLANK_SCALE * 0.15:
        raise LayoutError("The page is too long and narrow. Crop the blank to one page and try again.")
    return image.resize(size, Image.Resampling.LANCZOS)


_cache: dict[str, tuple[tuple[int, int], CustomLayout]] = {}
_lock = threading.RLock()


def _read(identity: str) -> CustomLayout | None:
    folder = LAYOUT_DIR / identity
    try:
        stamp = ((folder / "layout.json").stat().st_mtime_ns, (folder / "blank.png").stat().st_mtime_ns)
        with _lock:
            kept = _cache.get(identity)
            if kept and kept[0] == stamp:
                return kept[1]
        config = clean_config(json.loads((folder / "layout.json").read_text("utf-8")))
        with Image.open(folder / "blank.png") as image:
            ratio = LONG_SIDE / max(image.size)
            size = (max(1, round(image.width * ratio)), max(1, round(image.height * ratio)))
    except (OSError, ValueError):
        return None
    layout = CustomLayout(
        template_id=identity,
        title=config["title"],
        image_size=size,
        fields=[FieldSpec(f["id"], f["label"], f["type"], tuple(f["box"])) for f in config["fields"]],
        folder=folder,
        quick_check=config["quick_check"],
    )
    with _lock:
        _cache[identity] = (stamp, layout)
    return layout


# Built-in layouts are read the way added ones are: aligned to their blank page by
# its printed words and rules, with the blank's ink removed from each field. Their
# blanks ship with the app (tools/make_reader_blanks.py draws them).
BUILT_IN_BLANKS = ROOT / "eval" / "models" / "blanks"
READER_PREFIX = "built-in:"


def built_in_fields(template: FormTemplate) -> list[FieldSpec]:
    """A built-in layout's fields as someone adding it would box them.

    Checkboxes are boxed tightly around the printed square instead of the whole row.
    """
    width, height = template.image_size
    fields = []
    for spec in template.fields:
        x, y, w, h = spec.bbox_frac
        if spec.field_type == "checkbox":
            top, size = int(y * height), min(int(h * height) - 4, 18)
            x, y, w, h = (int(x * width) + 2) / width, (top + (int(h * height) - size) // 2) / height, size / width, size / height
        fields.append(FieldSpec(spec.field_id, spec.label, spec.field_type, (x, y, w, h)))
    return fields


_readers: dict[str, CustomLayout | None] = {}


def built_in_reader(template_id: str) -> CustomLayout | None:
    """The added-layout version of a built-in layout, or None without its blank."""
    with _lock:
        if template_id not in _readers:
            path = BUILT_IN_BLANKS / f"{template_id}.png"
            template = TEMPLATES.get(template_id)
            reader = None
            if template and path.is_file():
                with Image.open(path) as image:
                    blank = image.convert("L")
                reader = CustomLayout(
                    template_id=READER_PREFIX + template_id,
                    title=template.title,
                    image_size=template.image_size,
                    fields=built_in_fields(template),
                    folder=BUILT_IN_BLANKS,
                    quick_check=True,
                    _blank=blank,
                )
            _readers[template_id] = reader
        return _readers[template_id]


def reading_id(template_id: str) -> str:
    """The layout id that alignment and reading should use for a batch's layout."""
    return READER_PREFIX + template_id if built_in_reader(template_id) else template_id


def find(template_id: str) -> FormTemplate | None:
    if template_id in TEMPLATES:
        return TEMPLATES[template_id]
    if (template_id or "").startswith(READER_PREFIX):
        return built_in_reader(template_id[len(READER_PREFIX) :])
    return _read(template_id) if _ID.fullmatch(template_id or "") else None


def get(template_id: str) -> FormTemplate:
    layout = find(template_id)
    if layout is None:
        raise KeyError(template_id)
    return layout


def custom() -> list[CustomLayout]:
    if not LAYOUT_DIR.is_dir():
        return []
    names = sorted(p.name for p in LAYOUT_DIR.iterdir() if p.is_dir() and _ID.fullmatch(p.name))
    found = [layout for layout in (_read(name) for name in names if name not in TEMPLATES) if layout]
    return sorted(found, key=lambda layout: layout.title.lower())


def _write_json(path: Path, config: dict[str, Any]) -> None:
    handle, name = tempfile.mkstemp(dir=path.parent, suffix=".json")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        json.dump(config, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    os.replace(name, path)  # if it crashes you dont get a half-written layout


def create(config: Any, blank: Image.Image) -> CustomLayout:
    config, blank = clean_config(config), normalize_blank(blank)
    LAYOUT_DIR.mkdir(parents=True, exist_ok=True)
    identity = f"{slug(config['title'], '-', 'form')}-{uuid.uuid4().hex[:6]}"
    staging = Path(tempfile.mkdtemp(dir=LAYOUT_DIR, prefix="."))
    try:
        blank.save(staging / "blank.png")
        _write_json(staging / "layout.json", config)
        os.replace(staging, LAYOUT_DIR / identity)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    layout = _read(identity)
    if layout is None:
        raise LayoutError("The layout could not be saved. Check the data folder permissions.")
    return layout


def update(template_id: str, config: Any) -> CustomLayout:
    layout = find(template_id)
    if not isinstance(layout, CustomLayout):
        raise KeyError(template_id)
    _write_json(layout.folder / "layout.json", clean_config(config))
    return get(template_id)


def remove(template_id: str) -> None:
    layout = find(template_id)
    if not isinstance(layout, CustomLayout):
        raise KeyError(template_id)
    shutil.rmtree(layout.folder)
    with _lock:
        _cache.pop(template_id, None)


def config_of(layout: CustomLayout) -> dict[str, Any]:
    return {
        "title": layout.title,
        "quick_check": layout.quick_check,
        "fields": [
            {"id": f.field_id, "label": f.label, "type": f.field_type, "box": list(f.bbox_frac)} for f in layout.fields
        ],
    }


def blank_bytes(layout: CustomLayout) -> bytes:
    return (layout.folder / "blank.png").read_bytes()


def image_from(raw: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(raw))
    image.load()
    return image
