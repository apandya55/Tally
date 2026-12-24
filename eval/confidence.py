"""Calibrated probability that a reading is right.

Two logistic models, one for numbers and one for words, over the recognizer's own
signals and, on macOS, whether Apple Vision read the same thing. Coefficients are fitted on NIST calibration writers by
research/handwriting/calibrate.py and stored in eval/models/confidence.json.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from eval.handwriting import ALLOWED, compact, known_words, load_confidence, well_formed


@dataclass
class Evidence:
    text: str
    field_type: str
    signals: dict[str, float]
    vision: str | None  # None when Apple Vision is not available
    vision_confidence: float = 0.0


def digits(text: str) -> str:
    return re.sub(r"\D", "", text.replace("O", "0").replace("o", "0"))


def edit_ratio(left: str, right: str) -> float:
    if left == right:
        return 0.0
    row = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        new = [i]
        for j, b in enumerate(right, 1):
            new.append(min(new[-1] + 1, row[j] + 1, row[j - 1] + (a != b)))
        row = new
    return row[-1] / max(len(left), len(right), 1)


YES_OR_NO = {"y", "n", "yes", "no"}


def features(e: Evidence) -> list[float]:
    return number_features(e) if e.field_type in ALLOWED else word_features(e)


def word_features(e: Evidence) -> list[float]:
    s = e.signals
    read, seen = compact(e.text), compact(e.vision or "")
    return [
        max(-3.0, s["logp"] / max(s["length"], 1.0)),
        max(-20.0, s["logp"]),
        min(12.0, s["margin"]),
        min(s["length"], 30.0) / 10,
        known_words(e.text),
        float(e.field_type == "name"),
        float(e.field_type != "name" and read in YES_OR_NO),
        float(bool(seen) and seen == read),
        edit_ratio(read, seen) if seen else 1.0,
        e.vision_confidence,
    ]


def number_features(e: Evidence) -> list[float]:
    s = e.signals
    read, seen = digits(e.text), digits(e.vision or "")
    return [
        max(-6.0, s["logp"]),
        min(8.0, s["margin"]),
        max(-4.0, math.log(max(s["fit"], 1e-4))),
        s["length"] / 10,
        float(well_formed(e.text, e.field_type)),
        float(bool(seen) and seen == read),
        float(not seen),
        edit_ratio(read, seen) if seen else 0.0,
    ]


WORD_NAMES = ["logp_per_letter", "logp", "margin", "length", "known_words", "is_name", "yes_or_no", "vision_agrees", "vision_distance", "vision_confidence"]
WORDS_WITHOUT_VISION = 7
NAMES = ["logp", "margin", "fit", "length", "well_formed", "vision_agrees", "vision_empty", "vision_distance"]
WITHOUT_VISION = 5  # first five features dont need a second engine


def _model(e: Evidence) -> dict | None:
    fitted = load_confidence() or {}
    if e.field_type not in ALLOWED:
        fitted = fitted.get("words") or {}
    return fitted.get("with_vision" if e.vision is not None else "alone")


def probability_correct(e: Evidence) -> float:
    model = _model(e)
    if not model:
        return 0.5
    values = features(e)[: len(model["weights"])]
    z = model["bias"] + sum(w * v for w, v in zip(model["weights"], values, strict=True))
    return 1 / (1 + math.exp(-z))


def glance_cutoff(e: Evidence) -> float:
    """Readings at or above this are shown together for a quick check.

    It is the lowest score whose calibration readings were 99% right, kept separately
    for computers with and without Apple Vision.
    """
    model = _model(e)
    return model["glance"] if model else 2.0
