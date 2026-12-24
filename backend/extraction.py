"""Reading one aligned page: which engine reads each field, and how sure Tally is."""

from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image

from eval import layouts
from eval.confidence import Evidence, glance_cutoff, probability_correct
from eval.handwriting import ALLOWED, load_model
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


def engines_ready() -> bool:
    return bool(HANDWRITING or TESSERACT.available or VISION.available or VLM.available)


def read_field(crop: Image.Image, field_type: str, scale: float, trim: tuple[int, int] = (4, 6)) -> tuple[str, float, str]:
    """Return (text, probability the text is right, tier).

    The tier is "glance" when a calibrated score on unseen writers says the reading
    is almost always right, so a person can check it beside its neighbors instead of
    one at a time. Everything else is "check".
    """
    if field_type == "checkbox":
        box = read_checkbox(crop, scale)
        return box.text, box.confidence, "glance" if box.text else "check"
    if not has_ink(crop, scale, trim):
        return "", 0.95, "glance"
    if VLM.command:  # an operator configured their own local model
        reading = VLM.predict(crop, field_type)
        if reading.available and reading.text.strip():
            return reading.text.strip(), min(reading.confidence, 0.9), "check"
    numbers = field_type in ALLOWED
    vision = (
        VISION.predict(crop, field_type, candidates=not numbers) if VISION.available else Prediction("apple_vision", available=False)
    )
    readings = [vision.text, *vision.candidates] if vision.available and vision.text.strip() else None
    if HANDWRITING and numbers:
        text, signals = HANDWRITING.read(np.asarray(crop.convert("L")), field_type, readings)
        if text:
            evidence = Evidence(text, field_type, signals, vision.text if vision.available else None)
            probability = probability_correct(evidence)
            return text, probability, "glance" if probability >= glance_cutoff(evidence) else "check"
    text = ""
    if HANDWRITING and not numbers:  # the network checks Vision's readings against the ink
        text, _ = HANDWRITING.read(np.asarray(crop.convert("L")), field_type, readings)
    text = text.strip() or vision.text.strip()
    if not text and HANDWRITING:
        text, _ = HANDWRITING.read(np.asarray(crop.convert("L")), field_type)
    if not text and TESSERACT.available:
        text = TESSERACT.predict(crop, field_type).text.strip()
    # We dont have calibrated scores for words, so check em one at a time.
    return text, 0.5 if text else 0.02, "check"


FIELD_SLACK = (2, 6)  # template pixels added above and below a written field


def read_custom_field(
    layout: layouts.CustomLayout, image: Image.Image, blank: np.ndarray, spec, box: tuple[int, int, int, int]
) -> tuple[str, float, str]:
    """Read one answer on an added form by comparing the page with its blank."""
    scale = image.width / layout.image_size[0]
    left, top, right, bottom = box
    if spec.field_type == "checkbox":
        pad = round(3 * scale)
        area = (left - pad, top - pad, right + pad, bottom + pad)
        if area[0] < 0 or area[1] < 0 or area[2] > image.width or area[3] > image.height:
            return "", 0.02, "check"
        mark = read_mark(image.crop(area), blank[area[1] : area[3], area[0] : area[2]], scale, pad)
        text, confidence, tier = mark.text, mark.confidence, "glance" if mark.text else "check"
    else:
        # People write down onto the rule and a little past it, and a blurry page
        # lines up a pixel or two off, so read a bit below the box.
        top, bottom = max(0, top - round(FIELD_SLACK[0] * scale)), min(image.height, bottom + round(FIELD_SLACK[1] * scale))
        box = (left, top, right, bottom)
        crop, clean = remove_print(image.crop(box), blank[top:bottom, left:right], scale)
        text, confidence, tier = read_field(crop, spec.field_type, scale, (1, 1))
        if not clean:
            tier = "check"
    return text, confidence, tier


def _hold_for_review(fields: list[dict[str, Any]]) -> None:
    """Send an added form's answers to be checked one at a time, except its empty lines.

    Quick check scores were not measured on added forms, so people opt in per layout.
    Finding no ink does not use those scores. When every cell on a line of a sign-in
    sheet is empty, the line goes to the quick check, where each cell is still shown.
    """
    lines: dict[int, list[dict[str, Any]]] = {}
    for position, (row, _) in table_cells([field["label"] for field in fields]).items():
        lines.setdefault(row, []).append(fields[position])
    empty = {
        field["id"]
        for line in lines.values()
        if all(field["tier"] == "glance" and field["extracted"] in {"", "unchecked"} for field in line)
        for field in line
    }
    for field in fields:
        if field["id"] not in empty:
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
        text, confidence, tier = "", 0.02, "check"
        if image:
            sx, sy = image.width / width, image.height / height
            area = (int(x * sx), int(y * sy), int((x + w) * sx), int((y + h) * sy))
            if blank is not None:
                fx, fy, fw, fh = spec.bbox_frac  # tiny boxes need more detail than template pixels give
                area = tuple(
                    round(v) for v in (fx * image.width, fy * image.height, (fx + fw) * image.width, (fy + fh) * image.height)
                )
                text, confidence, tier = read_custom_field(template, image, blank, spec, area)
            else:
                text, confidence, tier = read_field(image.crop(area), spec.field_type, sx)
        fields.append(
            {
                "id": f"{form_id}:{spec.field_id}",
                "form_id": form_id,
                "field_id": spec.field_id,
                "label": spec.label,
                "field_type": spec.field_type,
                "bbox": [int(v * s) for v, s in zip(display.bbox_frac, (width, height, width, height), strict=True)],
                "extracted": text,
                "normalized": normalize_value(text, spec.field_type),
                "confidence": float(max(0.02, min(0.99, confidence))),
                "tier": tier,
                "flagged": True,
                "status": "pending",
                "reviewed_at": None,
            }
        )
    if is_custom and not template.quick_check:
        _hold_for_review(fields)
    return fields
