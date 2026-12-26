"""Register a filled page to its blank layout without using any field truth values.

Feature matches come from the blank page's printed text and rules. Failed
registration is explicit; callers must not claim that raw canonical crops are
aligned. Built-in layouts are drawn from code; added ones come from their blank page.
"""

import random
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from PIL import Image

from eval import layouts

# Keep the warp this many times bigger than the 850x1100 template so a 300 DPI
# scan doesnt get shrunk to 100 DPI before OCR/review.
MAX_OUTPUT_SCALE = 3.0
# Call it this layout only when most printed labels land in the right spots.
# This check doesnt depend on the feature matches.
MIN_LABEL_AGREEMENT = 0.6
LABEL_CORRELATION = 0.55


@dataclass
class Alignment:
    image: Image.Image
    ok: bool
    inliers: int = 0
    note: str = ""
    matrix: list | None = None  # 850x1100-space homography, reusable with warp_to_template
    rotation: int = 0  # counterclockwise degrees applied before warping (0, 90, 180, or 270)


# Blank pages, their features and their label spots never change, so each is worked out
# once and kept. Nothing below writes to them, so threads can share them.
KEPT_LAYOUTS = 32


@lru_cache(maxsize=KEPT_LAYOUTS)
def _reference(template_id):
    from tools.synth.renderer import render_form

    template = layouts.get(template_id)
    if isinstance(template, layouts.CustomLayout):
        return template.blank(template.image_size)
    image, _ = render_form(template, {}, random.Random(0))
    return np.array(image.convert("L"))


@lru_cache(maxsize=KEPT_LAYOUTS)
def _label_boxes(template_id):
    """Ink bounds of each printed label in the blank reference."""
    reference = _reference(template_id)
    template = layouts.get(template_id)
    if isinstance(template, layouts.CustomLayout):
        return text_anchors(reference)
    width, height = template.image_size
    boxes = []
    for field in template.fields:
        x, y, w, _ = field.bbox_frac
        left, top = int(x * width), int(y * height) - 15
        strip = reference[top : top + 14, left : min(width, left + max(int(w * width), 190))]
        columns = np.where((strip < 200).any(axis=0))[0]
        if len(columns):
            boxes.append((left + int(columns[0]), top, int(columns[-1] - columns[0]) + 1, 14))
    return boxes


def text_anchors(reference: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Printed words spread across a blank page, as (x, y, w, h).

    Words are distinctive at their own spot, which long rules and table edges are not.
    """
    import cv2

    paper = cv2.blur(cv2.dilate(reference, np.ones((25, 25), np.uint8)), (25, 25))
    ink = (reference < 0.8 * np.maximum(paper, 1)).astype(np.uint8)
    for shape in ((1, 28), (16, 1)):  # drop rules and box edges before joining letters
        ink &= 1 - cv2.dilate(cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones(shape, np.uint8)), np.ones((3, 3), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((3, 9), np.uint8)))
    height, width = reference.shape
    cells: dict[tuple[int, int], list] = {}
    for x, y, w, h, area in stats[1:count]:
        if 5 <= h <= 40 and w >= 14 and area >= 0.25 * w * h:
            box = (max(0, int(x) - 2), max(0, int(y) - 2), min(90, int(w) + 4), int(h) + 4)
            cells.setdefault((int(y) * 8 // height, int(x) * 5 // width), []).append((int(min(w, 90) * h), box))
    # Grab a few from each page area. One packed paragraph shouldnt decide the warp.
    return [box for found in cells.values() for _, box in sorted(found, reverse=True)[:4]]


@lru_cache(maxsize=KEPT_LAYOUTS)
def _geometry_boxes(template_id):
    """Patches that pin the warp: the printed labels and, on added forms, rule corners too.

    Added forms can have all their words at the top and a table below, which labels
    alone would leave free to stretch. Corners say where things are; only labels say
    which form it is, because every table has corners.
    """
    labels = _label_boxes(template_id)
    if not isinstance(layouts.get(template_id), layouts.CustomLayout):
        return labels
    import cv2

    reference = _reference(template_id)
    corners = cv2.goodFeaturesToTrack(reference, 120, 0.15, 40, blockSize=7)
    height, width = reference.shape
    boxes = [] if corners is None else [(int(x) - 12, int(y) - 12, 24, 24) for x, y in corners.reshape(-1, 2)]
    return labels + [b for b in boxes if b[0] >= 0 and b[1] >= 0 and b[0] + 24 <= width and b[1] + 24 <= height]


@lru_cache(maxsize=KEPT_LAYOUTS)
def _soft_reference(template_id):
    import cv2

    return cv2.GaussianBlur(_reference(template_id), (0, 0), 1.2)


def _label_hits(aligned_gray, template_id, reach, boxes=None):
    """Return (reference center, found center) for labels seen near their place."""
    import cv2

    reference = _soft_reference(template_id)
    page = cv2.GaussianBlur(aligned_gray, (0, 0), 1.0)
    hits = []
    for x, y, w, h in _label_boxes(template_id) if boxes is None else boxes:
        # Boxes start with their label, but long labels drift with printer spacing.
        # Use where the label starts.
        w = min(w, 90)
        top, left = max(0, y - reach), max(0, x - reach)
        window = page[top : y + h + reach, left : x + w + reach]
        patch = reference[y : y + h, x : x + w]
        if window.shape[0] < patch.shape[0] or window.shape[1] < patch.shape[1]:
            continue
        _, score, _, (found_x, found_y) = cv2.minMaxLoc(cv2.matchTemplate(window, patch, cv2.TM_CCOEFF_NORMED))
        if score >= LABEL_CORRELATION:
            hits.append(((x + w / 2, y + h / 2), (left + found_x + w / 2, top + found_y + h / 2)))
    return hits


def _label_agreement(aligned_gray, template_id) -> float:
    return len(_label_hits(aligned_gray, template_id, 6)) / max(1, len(_label_boxes(template_id)))


def _fit(aligned_gray, template_id) -> float:
    """How much of an added form's printing lands almost exactly in place."""
    boxes = _geometry_boxes(template_id)
    return len(_label_hits(aligned_gray, template_id, 3, boxes)) / max(1, len(boxes))


def _refine(cv2, gray, matrix, template_id, size):
    """Pull the warp onto the printed labels themselves."""
    for reach in (18, 8):
        page = cv2.warpPerspective(gray, matrix, size, borderValue=250)
        hits = _label_hits(page, template_id, reach, _geometry_boxes(template_id))
        if len(hits) < 8:
            return matrix
        wanted = np.float32([h[0] for h in hits]).reshape(-1, 1, 2)
        found = np.float32([h[1] for h in hits]).reshape(-1, 1, 2)
        correction, mask = cv2.findHomography(found, wanted, cv2.RANSAC, 2.5)
        if correction is None or mask is None or int(mask.sum()) < 8 or not np.isfinite(correction).all():
            return matrix
        matrix = correction @ matrix
    return matrix


@dataclass
class Features:
    """Distinctive points on a page, as fractions of its width and height."""

    points: np.ndarray
    descriptors: np.ndarray | None


ORB_POINTS = {"orb": 3000, "more orb": 6000}


def _detector(cv2, kind):
    # A new detector per call: OpenCV does not promise that one can be shared by threads.
    if kind in ORB_POINTS:
        return cv2.ORB_create(nfeatures=ORB_POINTS[kind], fastThreshold=8, edgeThreshold=8), cv2.NORM_HAMMING
    return cv2.SIFT_create(nfeatures=4000, contrastThreshold=0.015, edgeThreshold=15), cv2.NORM_L2


def _features(gray, kind) -> Features:
    import cv2

    points, descriptors = _detector(cv2, kind)[0].detectAndCompute(gray, None)
    height, width = gray.shape
    spots = np.float32([p.pt for p in points]) if points else np.empty((0, 2), np.float32)
    return Features(spots / np.float32([width, height]), descriptors)


@lru_cache(maxsize=KEPT_LAYOUTS)
def _reference_features(template_id, kind) -> Features:
    return _features(_reference(template_id), kind)


def small_gray(image: Image.Image) -> np.ndarray:
    """A grayscale page at matching size with its own proportions, whichever way up it is."""
    ratio = layouts.LONG_SIDE / max(image.size)
    size = (max(1, round(image.width * ratio)), max(1, round(image.height * ratio)))
    return np.asarray(image.resize(size, Image.Resampling.BILINEAR))


def _matches(kind, source: Features, reference: Features, ratio, size, projected=None, radius=None):
    """Matching points, as fractions of each page. projected limits each point to its neighborhood."""
    import cv2

    if source.descriptors is None or reference.descriptors is None:
        return None, None
    mask = None
    if projected is not None:
        target = reference.points * np.float32(size)
        across = projected[:, :1] - target[None, :, 0]
        down = projected[:, 1:] - target[None, :, 1]
        mask = (across * across + down * down <= radius**2).astype(np.uint8)
    pairs = cv2.BFMatcher(_detector(cv2, kind)[1]).knnMatch(source.descriptors, reference.descriptors, k=2, mask=mask)
    good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < ratio * p[1].distance]
    if not good:
        return None, None
    return source.points[[m.queryIdx for m in good]], reference.points[[m.trainIdx for m in good]]


def turn(points: np.ndarray, rotation: int) -> np.ndarray:
    """Where fractional points land once the page is rotated counterclockwise."""
    x, y = points[:, 0], points[:, 1]
    return np.stack({0: (x, y), 90: (y, 1 - x), 180: (1 - x, 1 - y), 270: (1 - y, x)}[rotation], axis=1)


def find_rotation(src, dst, page_size, size) -> tuple[int, int]:
    """(counterclockwise turn that makes the page upright, matches that agree on it).

    Features look the same whichever way up a page is, so one set of matches says
    how it is turned and nothing has to be tried four times.
    """
    import cv2

    if src is None or len(src) < 8:
        return 0, 0
    found, mask = cv2.estimateAffinePartial2D(
        src * np.float32(page_size), dst * np.float32(size), method=cv2.RANSAC, ransacReprojThreshold=8.0
    )
    if found is None or not np.isfinite(found).all():
        return 0, 0
    return round(-np.degrees(np.arctan2(found[1, 0], found[0, 0])) / 90) * 90 % 360, int(mask.sum())


def _candidates(kind, source: Features, src, dst, template_id, size):
    """Yield (homography, agreeing matches): from global matches, then guided ones.

    Repeated labels ("Name (row 1)" to "Name (row 4)") are ambiguous globally,
    so surviving matches can cluster in the title and leave the rest of the page
    unconstrained. A four-parameter similarity extrapolates safely from a small
    cluster; it then tells each printed feature which neighborhood to search.
    source and src are on the page once it is upright.
    """
    import cv2

    if src is None or len(src) < 8:
        return
    scale = np.float32(size)
    src, dst = src * scale, dst * scale
    matrix, mask = cv2.findHomography(src, dst, cv2.RANSAC, 3.0)
    if matrix is not None and mask is not None:
        yield matrix, int(mask.sum())
    similarity, mask = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=4.0)
    if similarity is None or mask is None or int(mask.sum()) < 8:
        return
    current = np.vstack([similarity, [0, 0, 1]])
    for radius in (40, 18, 8):
        projected = cv2.perspectiveTransform((source.points * scale).reshape(-1, 1, 2), current).reshape(-1, 2)
        src, dst = _matches(kind, source, _reference_features(template_id, kind), 0.85, size, projected, radius)
        if src is None or len(src) < 12:
            return
        matrix, mask = cv2.findHomography(src * scale, dst * scale, cv2.RANSAC, 3.0)
        if matrix is None or mask is None or not np.isfinite(matrix).all():
            return
        current = matrix
    yield current, int(mask.sum())


def _upright_gray(image: Image.Image, rotation: int, size) -> np.ndarray:
    """A grayscale page turned upright and stretched to the layout's size, as the matrices expect."""
    width, height = size
    work = image.resize((height, width) if rotation in {90, 270} else size, Image.Resampling.BILINEAR)
    return np.ascontiguousarray(np.rot90(np.asarray(work), rotation // 90))


def _score(gray, matrix, template_id, size) -> float:
    """0 when the printed labels say this is another form, else 1 plus how closely it fits."""
    import cv2

    page = cv2.warpPerspective(gray, matrix, size, borderValue=250)
    return _fit(page, template_id) + 1 if _label_agreement(page, template_id) >= MIN_LABEL_AGREEMENT else 0.0


# Good enough to stop looking: after the first try, and before the slower second detector.
FIT_AT_ONCE = 1.97
FIT_AFTER_GUIDED = 1.9
FEWEST_MATCHES = 12


def _locate(image: Image.Image, template_id: str, size) -> tuple[float, int, np.ndarray | None, int]:
    """(score, agreeing matches, matrix, rotation) for the best warp onto this layout."""
    import cv2

    width, height = size
    image = image.convert("L")
    page = small_gray(image)
    corners = np.float32([[0, 0], [width, 0], [width, height], [0, height]]).reshape(-1, 1, 2)
    best = (0.0, 0, None, 0)
    for kind in ("orb", "sift", "more orb"):
        source = _features(page, kind)
        src, dst = _matches(kind, source, _reference_features(template_id, kind), 0.7, size)
        rotation, agreeing = find_rotation(src, dst, page.shape[::-1], size)
        if agreeing < 8:
            continue
        source, src = Features(turn(source.points, rotation), source.descriptors), turn(src, rotation)
        gray = _upright_gray(image, rotation, size)
        for matrix, count in _candidates(kind, source, src, dst, template_id, size):
            if count < FEWEST_MATCHES or not np.isfinite(matrix).all():
                continue
            for option in (_refine(cv2, gray, matrix, template_id, size), matrix):
                # Reject wild warps, but only after the labels had a chance to pull them
                # straight. However few of the matches agreed, the label check decides.
                if np.max(np.abs(cv2.perspectiveTransform(corners, option) - corners)) > max(width, height) * 0.35:
                    continue
                score = _score(gray, option, template_id, size)
                if score > best[0]:
                    best = (score, count, option, rotation)
                if best[0] >= FIT_AT_ONCE:
                    return best
        if best[0] >= (FIT_AFTER_GUIDED if kind == "orb" else MIN_LABEL_AGREEMENT):
            break
    return best


def align_to_template(image: Image.Image, template_id: str) -> Alignment:
    template_id = layouts.reading_id(template_id)
    template = layouts.find(template_id)
    if template is None:
        return Alignment(image, False, note="This form's layout was removed, so its answers could not be located.")
    try:
        import cv2  # noqa: F401
    except ImportError:
        return Alignment(
            image,
            False,
            note="Page alignment needs OpenCV, which is not installed. Re-run ./dev.sh to reinstall local dependencies.",
        )
    original = image.convert("RGB")
    score, count, matrix, rotation = _locate(original, template_id, template.image_size)
    if matrix is not None and score >= MIN_LABEL_AGREEMENT:
        return Alignment(
            warp_to_template(original, template_id, matrix.tolist(), rotation=rotation),
            True,
            count,
            "Printed template anchors aligned locally.",
            matrix.tolist(),
            rotation=rotation,
        )
    return Alignment(
        image,
        False,
        note="Layout could not be aligned. Check the selected layout and retake a flat scan; review the full form.",
    )


def fields_outside(template_id: str, matrix: list, margin: float = 0.01) -> list[str]:
    """Labels of fields that fall off the edge of the picture this matrix was found in."""
    width, height = layouts.get(layouts.reading_id(template_id)).image_size
    try:
        back = np.linalg.inv(np.array(matrix, dtype=float))
    except np.linalg.LinAlgError:
        return [" ".join(field.label.split()) for field in layouts.get(template_id).fields]
    missing = []
    for field in layouts.get(template_id).fields:
        x, y, w, h = field.bbox_frac
        corners = np.array([[a * width, b * height, 1.0] for a in (x, x + w) for b in (y, y + h)]).T
        found = back @ corners
        if np.any(np.abs(found[2]) < 1e-12):
            missing.append(" ".join(field.label.split()))
            continue
        across, down = found[0] / found[2] / width, found[1] / found[2] / height
        if min(across.min(), down.min()) < -margin or max(across.max(), down.max()) > 1 + margin:
            missing.append(" ".join(field.label.split()))
    return missing


def warp_to_template(image: Image.Image, template_id: str, matrix: list, rotation: int = 0) -> Image.Image:
    """Warp the original pixels, not the reduced copy used for matching."""
    import cv2

    width, height = layouts.get(template_id).image_size
    original = image.convert("RGB")
    if rotation in {90, 180, 270}:
        original = original.rotate(rotation, expand=True)
    scale = min(MAX_OUTPUT_SCALE, max(1.0, original.width / width))
    to_work = np.diag([width / original.width, height / original.height, 1.0])
    to_output = np.diag([scale, scale, 1.0])
    aligned = cv2.warpPerspective(
        np.array(original),
        to_output @ np.array(matrix) @ to_work,
        (round(width * scale), round(height * scale)),
        flags=cv2.INTER_LINEAR,
        borderValue=(252, 250, 248),
    )
    return Image.fromarray(aligned)
