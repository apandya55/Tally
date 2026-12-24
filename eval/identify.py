"""Work out which layout a page is, so nobody has to say what they are uploading."""

from __future__ import annotations

import numpy as np
from PIL import Image

from eval import layouts
from eval.alignment import (
    MIN_LABEL_AGREEMENT,
    _candidates,
    _features,
    _geometry_boxes,
    _label_agreement,
    _label_hits,
    _matches,
    _reference_features,
    _refine,
    _upright_gray,
    find_rotation,
    small_gray,
    turn,
)

MIN_MATCHES = 10  # printed features that must agree before a layout is looked at closely
CLOSEST = 4  # layouts looked at closely, best first
LOOK_ALIKE = 0.4  # share of the winner's matches another layout needs to still be in the running


def _evidence(gray, features, src, dst, rotation: int, template_id: str, size) -> float:
    """How much more of this layout's printing is on the page than missing from it. 0 means no match.

    When one form is a longer version of another, both can match. Counting what is
    missing as well as what is there tells them apart in both directions.
    """
    import cv2

    upright = type(features)(turn(features.points, rotation), features.descriptors)
    boxes = _geometry_boxes(template_id)
    best = 0.0
    for matrix, count in _candidates("orb", upright, turn(src, rotation), dst, template_id, size):
        if count < MIN_MATCHES or not np.isfinite(matrix).all():
            continue
        warped = cv2.warpPerspective(gray, _refine(cv2, gray, matrix, template_id, size), size, borderValue=250)
        if _label_agreement(warped, template_id) < MIN_LABEL_AGREEMENT:
            continue
        hits = len(_label_hits(warped, template_id, 3, boxes))
        best = max(best, 1.0, 2.0 * hits - len(boxes))
        if hits >= 0.9 * len(boxes):
            break
    return best


def identify(image: Image.Image, template_ids: list[str]) -> str | None:
    """The layout this page was printed from, in any of four rotations, or None.

    The page's features are found once and compared with each blank's. Only the closest
    few layouts are then checked the way alignment checks a page: most of the printed
    labels have to be where the blank has them.
    """
    page = image.convert("L")
    gray = small_gray(page)
    features = _features(gray, "orb")
    found = []
    for template_id in dict.fromkeys(template_ids):
        reading = layouts.reading_id(template_id)
        template = layouts.find(reading)
        if template is None:
            continue
        src, dst = _matches("orb", features, _reference_features(reading, "orb"), 0.7, template.image_size)
        rotation, agreeing = find_rotation(src, dst, gray.shape[::-1], template.image_size)
        if agreeing >= MIN_MATCHES:
            found.append((agreeing, template_id, reading, src, dst, rotation, template.image_size))
    found.sort(key=lambda row: -row[0])
    best, answer, needed = 0.0, None, 0.0
    upright: dict[tuple, np.ndarray] = {}
    for agreeing, template_id, reading, src, dst, rotation, size in found[:CLOSEST]:
        if agreeing < needed:  # shares a few words with the page, but another form is already on it
            break
        if (rotation, size) not in upright:
            upright[rotation, size] = _upright_gray(page, rotation, size)
        score = _evidence(upright[rotation, size], features, src, dst, rotation, reading, size)
        if score > best:
            best, answer, needed = score, template_id, max(needed, agreeing * LOOK_ALIKE)
    return answer
