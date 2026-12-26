"""Reading one aligned page: which engine reads each field, and how sure Tally is."""

from __future__ import annotations

import re
from dataclasses import dataclass
from dataclasses import field as made_by
from typing import Any

import numpy as np
from PIL import Image

from eval import layouts
from eval.confidence import Evidence, glance_cutoff, probability_correct
from eval.handwriting import ALLOWED, load_model, other_readings
from eval.layouts import table_cells
from eval.pipeline import (
    AppleVisionEngine,
    LocalVLMEngine,
    Prediction,
    TesseractEngine,
    has_ink,
    normalize_value,
    read_checkbox,
    read_mark,
    remove_print,
)

TESSERACT = TesseractEngine(psm=7, preprocess="gray")
VISION = AppleVisionEngine()
VLM = LocalVLMEngine()
HANDWRITING = load_model()
ALWAYS_ASK_VISION = False  # calibrate.py turns this on, to see both engines on every number


def engines_ready() -> bool:
    return bool(HANDWRITING or TESSERACT.available or VISION.available or VLM.available)


@dataclass
class Reading:
    """What Tally read in one field.

    The tier is "glance" when a calibrated score on unseen writers says the reading
    is almost always right, so a person can check it beside its neighbors instead of
    one at a time. Everything else is "check". options are other plausible readings.
    """

    text: str = ""
    confidence: float = 0.02
    tier: str = "check"
    options: list[str] = made_by(default_factory=list)
    evidence: Evidence | None = None  # what the confidence was computed from


_AMOUNT = re.compile(r"([\dIlOoSZ]{1,4})\s*(mi|miles?|km|mins?|minutes?|hrs?|hours?|lbs?|yrs?|years?)\b(.*)", re.IGNORECASE)
_LOOKALIKES = str.maketrans("IlOoSsZz", "11005522")


def tidy_amount(text: str) -> str:
    """Write an amount with its unit one way: "9mi" and "9 Mi" become "9 mi", and "S min" becomes "5 min"."""
    found = _AMOUNT.fullmatch(text)
    if not found:
        return text
    number, unit, rest = found.groups()
    return f"{number.translate(_LOOKALIKES)} {unit.lower()}{rest}"


def _score(ranked: list[tuple[str, float]], signals: dict[str, float], field_type: str, vision: Prediction | None) -> Reading:
    if field_type not in {*ALLOWED, "name"}:
        ranked = [(tidy_amount(reading.strip()), score) for reading, score in ranked]
    text = ranked[0][0].strip() if ranked else ""
    if not text:
        return Reading()
    seen = (vision.text, vision.confidence) if vision and vision.available else (None, 0.0)
    evidence = Evidence(text, field_type, signals, *seen)
    probability = probability_correct(evidence)
    tier = "glance" if probability >= glance_cutoff(evidence) else "check"
    return Reading(text, probability, tier, other_readings(ranked, text, field_type), evidence)


def read_field(crop: Image.Image, field_type: str, scale: float, trim: tuple[int, int] = (4, 6)) -> Reading:
    if field_type == "checkbox":
        box = read_checkbox(crop, scale)
        return Reading(box.text, box.confidence, "glance" if box.text else "check")
    if not has_ink(crop, scale, trim):
        return Reading("", 0.95, "glance")
    if VLM.command:  # an operator configured their own local model
        reading = VLM.predict(crop, field_type)
        if reading.available and reading.text.strip():
            return Reading(reading.text.strip(), min(reading.confidence, 0.9))
    numbers = field_type in ALLOWED
    seen = HANDWRITING.look(np.asarray(crop.convert("L"))) if HANDWRITING else None
    if numbers and HANDWRITING and VISION.available and not ALWAYS_ASK_VISION:
        # Past the same 99% cutoff a computer without Vision uses, a second opinion only takes time.
        sure = _score(*HANDWRITING.rank_seen(seen, field_type), field_type, None)
        if sure.tier == "glance":
            return sure
    vision = (
        VISION.predict(crop, field_type, candidates=not numbers) if VISION.available else Prediction("apple_vision", available=False)
    )
    readings = [vision.text, *vision.candidates] if vision.available and vision.text.strip() else None
    ranked, signals = HANDWRITING.rank_seen(seen, field_type, readings) if HANDWRITING else ([], {})
    # The network checks Vision's readings against the ink. If it has none, take Vision's.
    scored = _score(ranked, signals, field_type, vision)
    if scored.text:
        return scored
    text = vision.text.strip()
    if not text and TESSERACT.available:
        text = TESSERACT.predict(crop, field_type).text.strip()
    # These engines have no calibrated score, so their readings are checked one at a time.
    return Reading(text, 0.5 if text else 0.02, "check", other_readings(ranked, text, field_type))


FIELD_SLACK = (2, 6)  # template pixels added above and below a written field


def read_custom_field(
    layout: layouts.CustomLayout, image: Image.Image, blank: np.ndarray, spec, box: tuple[int, int, int, int]
) -> Reading:
    """Read one answer on an added form by comparing the page with its blank."""
    scale = image.width / layout.image_size[0]
    left, top, right, bottom = box
    if spec.field_type == "checkbox":
        pad = round(3 * scale)
        area = (left - pad, top - pad, right + pad, bottom + pad)
        if area[0] < 0 or area[1] < 0 or area[2] > image.width or area[3] > image.height:
            return Reading()
        mark = read_mark(image.crop(area), blank[area[1] : area[3], area[0] : area[2]], scale, pad)
        return Reading(mark.text, mark.confidence, "glance" if mark.text else "check")
    # People write down onto the rule and a little past it, and a blurry page
    # lines up a pixel or two off, so read a bit below the box.
    left, right = max(0, left), min(image.width, right)
    top, bottom = max(0, top - round(FIELD_SLACK[0] * scale)), min(image.height, bottom + round(FIELD_SLACK[1] * scale))
    if right <= left or bottom <= top:
        return Reading()
    crop, clean = remove_print(image.crop((left, top, right, bottom)), blank[top:bottom, left:right], scale)
    reading = read_field(crop, spec.field_type, scale, (1, 1))
    if not clean:
        reading.tier = "check"
    return reading


def _hold_for_review(fields: list[dict[str, Any]]) -> None:
    """Mark every written answer on an added form to be accepted by a person.

    Confidence scores were not measured on added forms, so people opt in per layout.
    Finding no ink does not use those scores. On a sign-in sheet, a cell with no ink stays
    sure, and so does an unticked box on a line nobody wrote on. Both are still shown.
    """
    lines: dict[int, list[dict[str, Any]]] = {}
    for position, (row, _) in table_cells([field["label"] for field in fields]).items():
        lines.setdefault(row, []).append(fields[position])
    sure = set()
    for line in lines.values():
        empty = [field for field in line if field["tier"] == "glance" and field["extracted"] in {"", "unchecked"}]
        sure |= {field["id"] for field in empty if not field["extracted"] or len(empty) == len(line)}
    for field in fields:
        if field["id"] not in sure:
            field["tier"] = "check"


def extract_fields(form_id: str, template_id: str, image: Image.Image | None) -> list[dict[str, Any]]:
    shown = layouts.get(template_id)  # boxes the reviewer sees
    template = layouts.get(layouts.reading_id(template_id))  # boxes that get read
    width, height = template.image_size
    is_custom = isinstance(template, layouts.CustomLayout)
    blank = template.blank(image.size) if is_custom and image else None
    fields = []
    for spec, display in zip(template.fields, shown.fields, strict=True):
        left, top, w, h = spec.bbox_frac
        x, y, w, h = int(left * width), int(top * height), int(w * width), int(h * height)
        reading = Reading()
        if image:
            sx, sy = image.width / width, image.height / height
            area = (int(x * sx), int(y * sy), int((x + w) * sx), int((y + h) * sy))
            if blank is not None:
                fx, fy, fw, fh = spec.bbox_frac  # tiny boxes need more detail than template pixels give
                area = tuple(
                    round(v) for v in (fx * image.width, fy * image.height, (fx + fw) * image.width, (fy + fh) * image.height)
                )
                reading = read_custom_field(template, image, blank, spec, area)
            else:
                reading = read_field(image.crop(area), spec.field_type, sx)
        fields.append(
            {
                "id": f"{form_id}:{spec.field_id}",
                "form_id": form_id,
                "field_id": spec.field_id,
                "label": spec.label,
                "field_type": spec.field_type,
                "bbox": [int(v * s) for v, s in zip(display.bbox_frac, (width, height, width, height), strict=True)],
                "extracted": reading.text,
                "normalized": normalize_value(reading.text, spec.field_type),
                "confidence": float(max(0.02, min(0.99, reading.confidence))),
                "tier": reading.tier,
                "options": reading.options,
                "flagged": True,
                "status": "pending",
                "reviewed_at": None,
            }
        )
    if is_custom and not template.quick_check:
        _hold_for_review(fields)
    return fields
