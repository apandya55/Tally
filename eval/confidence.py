"""Calibrated probability that a digit reading is right.

A logistic model over the recognizer's own signals and, on macOS, whether Apple
Vision read the same digits. Coefficients are fitted on NIST calibration writers by
research/handwriting/calibrate.py and stored in eval/models/confidence.json.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from eval.handwriting import load_confidence, well_formed


@dataclass
class Evidence:
    text: str
    field_type: str
    signals: dict[str, float]
    vision: str | None  # None when Apple Vision is not available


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


def features(e: Evidence) -> list[float]:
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


NAMES = ["logp", "margin", "fit", "length", "well_formed", "vision_agrees", "vision_empty", "vision_distance"]
WITHOUT_VISION = 5  # first five features dont need a second engine


def probability_correct(e: Evidence) -> float:
    fitted = load_confidence()
    if not fitted:
        return 0.5
    values = features(e)
    model = fitted["with_vision"] if e.vision is not None else fitted["alone"]
    if e.vision is None:
        values = values[:WITHOUT_VISION]
    z = model["bias"] + sum(w * v for w, v in zip(model["weights"], values, strict=True))
    return 1 / (1 + math.exp(-z))


def glance_cutoff(e: Evidence) -> float:
    """Readings at or above this are shown together for a quick check.

    It is the lowest score whose calibration readings were 99% right, kept separately
    for computers with and without Apple Vision.
    """
    fitted = load_confidence()
    if not fitted:
        return 2.0
    return fitted["with_vision" if e.vision is not None else "alone"]["glance"]
