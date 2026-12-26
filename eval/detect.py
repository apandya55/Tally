"""Suggest answer boxes on a blank form: ruled lines, table cells, boxes, fillable fields.

Suggestions only save drawing. A person checks every box before a layout is saved.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

import numpy as np
from PIL import Image

from eval.layouts import LONG_SIDE, MAX_FIELDS

Word = tuple[float, float, float, float, str]  # x0, y0, x1, y1 as page fractions, text

# First match wins, so specific words go before general ones.
_TYPES = [
    ("email", r"e-?mail"),
    ("phone", r"phone|mobile|cell(?! ?\w)|telephone|\btel\b|fax"),
    ("zip", r"\bzip\b|post(al)? ?code"),
    ("date", r"\bdate|\bdob\b|birth ?day|\bd\.o\.b"),
    ("address", r"address|street"),
    ("integer", r"\bage\b|how many|number (of|in)|# ?(of|in|\w)|\bqty\b|quantity|\bcount\b|hours|total (people|guests)"),
    ("digits", r"\b(id|case|account|member|student|badge|employee|patient|record|invoice|order|license)\b.*(#|no\b|num|id)|\bid\b|\bssn\b"),
    ("name", r"name|signature|signed|initials|contact person|guardian|\bparent\b"),
]


@dataclass
class Box:
    x: float
    y: float
    w: float
    h: float
    kind: str  # line, cell, check, comb
    label: str = ""

    @property
    def right(self):
        return self.x + self.w

    @property
    def bottom(self):
        return self.y + self.h

    def covers(self, x, y):
        return self.x <= x <= self.right and self.y <= y <= self.bottom


def guess_type(label: str) -> str:
    text = label.lower()
    return next((kind for kind, pattern in _TYPES if re.search(pattern, text)), "free_text")


def _overlap(a0, a1, b0, b1):
    """Share of the shorter span that the two spans have in common."""
    return max(0.0, min(a1, b1) - max(a0, b0)) / max(1e-6, min(a1 - a0, b1 - b0))


def _ink(gray: np.ndarray, u: float) -> np.ndarray:
    import cv2

    reach = int(24 * u) | 1
    small = cv2.resize(gray, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    paper = cv2.blur(cv2.dilate(small, np.ones((reach // 4 | 1,) * 2, np.uint8)), (reach // 4 | 1,) * 2)
    paper = cv2.resize(paper, gray.shape[::-1], interpolation=cv2.INTER_LINEAR)
    dark = (gray < 0.86 * np.maximum(paper, 1)).astype(np.uint8)
    solid = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((int(12 * u),) * 2, np.uint8))
    return dark & (1 - solid)  # headers and logos arent lines


def deskew(page: Image.Image) -> Image.Image:
    """Straighten a slightly turned scan, so rules are horizontal and boxes fit them."""
    import cv2

    gray = np.asarray(page.convert("L"))
    if min(gray.shape) < 8:
        return page
    ratio = 1000 / max(gray.shape)
    new_w = max(1, round(gray.shape[1] * ratio))
    new_h = max(1, round(gray.shape[0] * ratio))
    small = cv2.resize(gray, (new_w, new_h), interpolation=cv2.INTER_AREA)
    dark = _ink(small, max(small.shape) / LONG_SIDE).astype(np.float32)
    height, width = dark.shape

    def sharpness(angle):
        turn = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1)
        return float((np.diff(cv2.warpAffine(dark, turn, (width, height)).sum(axis=1)) ** 2).sum())

    best = max(np.arange(-3, 3.01, 0.25), key=sharpness)
    best = max(np.arange(best - 0.2, best + 0.21, 0.05), key=sharpness)
    if abs(best) < 0.05 or sharpness(best) < 1.05 * sharpness(0):
        return page
    return page.rotate(float(best), resample=Image.Resampling.BICUBIC, fillcolor=(255, 255, 255))


def _runs(dark: np.ndarray, u: float, length: float, horizontal: bool):
    """Long thin straight runs of ink, as (x, y, w, h)."""
    import cv2

    span = int(length * u)
    shape = (1, span) if horizontal else (span, 1)
    slack = (int(u) | 1, 1) if horizontal else (1, int(u) | 1)
    seams = (1, int(1.5 * u) | 1) if horizontal else (int(1.5 * u) | 1, 1)
    joined = cv2.morphologyEx(cv2.dilate(dark, np.ones(slack, np.uint8)), cv2.MORPH_CLOSE, np.ones(seams, np.uint8))
    mask = cv2.morphologyEx(joined, cv2.MORPH_OPEN, np.ones(shape, np.uint8))
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    runs = []
    for x, y, w, h, _ in stats[1:]:
        thick = h if horizontal else w
        # Letters can join up into a line of text, but ruled lines dont leave gaps.
        band = dark[max(0, y - int(u)) : y + h + int(u) + 1, x : x + w] if horizontal else None
        if thick <= 6 * u and (band is None or band.any(axis=0).mean() > 0.96):
            runs.append((int(x), int(y), int(w), int(h)))
    return runs, mask


def _rectangles(dark: np.ndarray, u: float, grid: np.ndarray) -> list[Box]:
    """Closed boxes: table cells, outlined answers, and checkboxes."""
    import cv2

    height, width = dark.shape
    boxes: list[Box] = []

    def add(x, y, w, h):
        for other in boxes:
            if abs(other.x - x) < 4 * u and abs(other.y - y) < 4 * u and abs(other.w - w) < 6 * u and abs(other.h - h) < 6 * u:
                return
        boxes.append(Box(x, y, w, h, "cell"))

    count, labels, stats, _ = cv2.connectedComponentsWithStats(1 - cv2.dilate(grid, np.ones((3, 3), np.uint8)), connectivity=4)
    for index in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[index])
        if x == 0 or y == 0 or x + w == width or y + h == height:
            continue
        if w >= 10 * u and h >= 10 * u and h <= 320 * u and w * h <= 0.5 * width * height and area >= 0.8 * w * h:
            add(x, y, w, h)
    # Small boxes have sides too short for the grid. Find the holes in the ink instead.
    closed = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))  # faint sides of scanned boxes
    contours, tree = cv2.findContours(closed, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    for contour, node in zip(contours, tree[0] if tree is not None else [], strict=False):
        if node[3] < 0:
            continue
        x, y, w, h = cv2.boundingRect(contour)
        if 7 * u <= w <= 40 * u and 7 * u <= h <= 45 * u and cv2.contourArea(contour) >= 0.86 * (w - 1) * (h - 1):
            add(x, y, w, h)
    return boxes


def _combs(boxes: list[Box], u: float) -> list[Box]:
    """Join one-character boxes printed side by side into one answer."""
    result, rest = [], sorted(boxes, key=lambda b: (round(b.y / (6 * u)), b.x))
    while rest:
        run = [rest.pop(0)]
        if run[0].w <= 34 * u and run[0].h <= 45 * u:
            for other in list(rest):
                last = run[-1]
                if (
                    abs(other.y - last.y) < 3 * u
                    and abs(other.h - last.h) < 3 * u
                    and abs(other.w - last.w) < 4 * u
                    and 0 <= other.x - last.right <= 4 * u
                ):
                    run.append(other)
                    rest.remove(other)
        if len(run) >= 3:
            first, last = run[0], run[-1]
            result.append(Box(first.x, first.y, last.right - first.x, first.h, "comb"))
        else:
            for box in run:
                square = max(box.w, box.h) <= 24 * u and 0.7 <= box.w / box.h <= 1.43
                result.append(replace(box, kind="check" if square else "cell"))
    return result


def _clean_label(text: str) -> str:
    text = re.sub(r"[_.…]{3,}|[☐□▢❏❑○◯|]", " ", text)
    return " ".join(text.split()).strip(" :;,-–—*")[:120]


class _Labels:
    """Finds the printed words that name an answer."""

    def __init__(self, words: list[Word], boxes: list[Box], width: int, height: int, u: float):
        self.u, self.boxes = u, boxes
        self.words = [
            (x0 * width, y0 * height, x1 * width, y1 * height, text)
            for x0, y0, x1, y1, text in words
            if _clean_label(text) or text.strip() in {"#", "&", "-"}
        ]

    def inside(self, box: Box):
        return [w for w in self.words if box.covers((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)]

    def join(self, words) -> str:
        rows: list[list] = []
        for word in sorted(words, key=lambda w: (w[1] + w[3])):
            if rows and abs((rows[-1][0][1] + rows[-1][0][3]) / 2 - (word[1] + word[3]) / 2) < 5 * self.u:
                rows[-1].append(word)
            else:
                rows.append([word])
        return _clean_label(" ".join(w[4] for row in rows for w in sorted(row, key=lambda w: w[0])))

    def _row(self, top, bottom):
        middle = [w for w in self.words if top <= (w[1] + w[3]) / 2 <= bottom]
        return sorted(middle, key=lambda w: w[0])

    def _blocked(self, x0, x1, box):
        """Another answer sits between the label and this one."""
        return any(
            o is not box and not o.covers(box.x + box.w / 2, box.y + box.h / 2) and _overlap(o.y, o.bottom, box.y, box.bottom) > 0.4 and o.x < x1 and o.right > x0 and min(o.right, x1) - max(o.x, x0) > self.u
            for o in self.boxes
        )

    def beside(self, box: Box, side: str, reach: float = 72) -> str:
        u = self.u
        pad = 3 * u if box.kind == "check" else 0
        row = self._row(box.y - pad, box.bottom + max(pad, 4 * u))
        found, edge = [], box.x if side == "left" else box.right
        for word in reversed(row) if side == "left" else row:
            gap = edge - word[2] if side == "left" else word[0] - edge
            if gap < -3 * u:
                continue
            if gap > (reach * u if not found else 9 * u):
                break
            if self._blocked(*((word[2], edge) if side == "left" else (edge, word[0])), box):
                break
            found.append(word)
            edge = word[0] if side == "left" else word[2]
        return self.join(found)

    def above(self, box: Box) -> str:
        u = self.u
        row = [
            w for w in self._row(box.y - 26 * u, box.y + 3 * u) if w[2] > box.x - 4 * u and w[0] < box.right + 2 * u
        ]
        if not row:
            return ""
        nearest = max((w[1] + w[3]) / 2 for w in row)
        found = sorted((w for w in row if (w[1] + w[3]) / 2 > nearest - 5 * u), key=lambda w: w[0])
        for word in self._row(nearest - 5 * u, nearest + 5 * u):  # labels run past a small box
            if box.kind == "check" and 0 <= word[0] - found[-1][2] < 9 * u:
                found.append(word)
        return self.join(found)

    def below(self, box: Box) -> str:
        u = self.u
        return self.join(
            [w for w in self._row(box.bottom + 1, box.bottom + 16 * u) if w[0] > box.x - 8 * u and w[2] < box.right + 8 * u]
        )


def _column_heading(cell: Box, headers: list[tuple[Box, str]], u: float) -> str:
    """The printed heading over a table cell, read through headings stacked in two rows."""
    above = [h for h in headers if h[0].bottom <= cell.y + 4 and _overlap(h[0].x, h[0].right, cell.x, cell.right) > 0.7]
    if not above:
        return ""
    nearest, text = max(above, key=lambda h: h[0].bottom)
    over = [h for h in above if abs(h[0].bottom - nearest.y) < 5 * u]
    if over:
        upper, group = max(over, key=lambda h: h[0].bottom)
        # A note under several columns names none of them, so use the column's own heading.
        if nearest.w > 1.5 * cell.w and upper.w < 1.5 * cell.w:
            return group
        # "Yes" and "No" mean nothing without the question printed over both.
        if nearest.w < 1.5 * cell.w and upper.w > 1.5 * nearest.w:
            return f"{group} {text}"
    return text


def _table_labels(cells: list[Box], headers: list[tuple[Box, str]], u: float) -> None:
    """Name empty table cells from the row and column headings."""
    rows: dict[str, int] = {}
    lines: list[tuple[Box, int]] = []
    stacked: list[Box] = []
    for cell in sorted((c for c in cells if not c.label), key=lambda c: (c.y, c.x)):
        # A heading names the whole cell, so one that spans half of it is some other line's.
        left = [
            h for h in headers
            if h[0].right <= cell.x + 4 and min(h[0].bottom, cell.bottom) - max(h[0].y, cell.y) > 0.7 * cell.h
        ]
        numbered = [h for h in left if re.fullmatch(r"#?\d{1,3}[.)]?", h[1])]
        named = [h for h in left if h not in numbered]
        row = max(named or left, key=lambda h: h[0].right)[1] if left else ""
        column = _column_heading(cell, headers, u)
        if numbered and named:
            # Name over County, both beside a printed 3: the number says whose they are.
            cell.label = f"{max(numbered, key=lambda h: h[0].right)[1]}: {row}"
        elif row and column:
            cell.label = f"{row}: {column}"
        elif column:
            rows[column] = rows.get(column, 0) + 1
            cell.label = f"{column} (row {rows[column]})"
            lines.append((cell, rows[column]))
        else:
            cell.label = row
            stacked.append(cell)
    # Two answers stacked on one line of the table belong to the person on that line.
    for cell in stacked:
        beside = [
            (abs(tall.x - cell.x), number) for tall, number in lines
            if tall.h > 1.5 * cell.h and min(tall.bottom, cell.bottom) - max(tall.y, cell.y) > 0.7 * cell.h
        ]
        if cell.label and beside:
            cell.label = f"{cell.label} (row {min(beside)[1]})"


def detect_fields(page: Image.Image, words: list[Word]) -> list[dict]:
    """Return suggested fields in reading order, with boxes as page fractions."""
    gray = np.asarray(page.convert("L"))
    height, width = gray.shape
    u = max(height, width) / LONG_SIDE
    dark = _ink(gray, u)
    rules, row_mask = _runs(dark, u, 34, True)
    _, column_mask = _runs(dark, u, 14, False)
    boxes = _combs(_rectangles(dark, u, row_mask | column_mask), u)
    labels = _Labels(words, boxes, width, height, u)

    # O and D have holes too. Printed words help rule those out, but a one-letter
    # "word" is usually just the box getting misread.
    def is_letter(box):
        return any(
            w[0] <= box.x + box.w / 2 <= w[2] and w[1] <= box.y + box.h / 2 <= w[3]
            and len(re.sub(r"[^A-Za-z0-9]", "", w[4])) >= 2
            and (w[2] - w[0]) < 3.2 * len(w[4]) * box.w
            for w in labels.words
        )

    small = [b for b in boxes if b.kind == "check" and not is_letter(b)]
    labels.words = [
        w for w in labels.words
        if len(w[4].strip()) > 1 or not any(b.covers((w[0] + w[2]) / 2, (w[1] + w[3]) / 2) for b in small)
    ]
    cells = [b for b in boxes if b.kind == "comb" or (b.kind == "cell" and not (b.w < 14 * u and is_letter(b)))]
    fields, headers = list(small), []

    lines: list[Box] = []
    for x, y, w, h in rules:
        edge = any(
            min(abs(y + h / 2 - b.y), abs(y + h / 2 - b.bottom)) < 6 * u and _overlap(x, x + w, b.x, b.right) > 0.5
            for b in boxes
        )
        band = dark[max(0, int(y - 5 * u)) : max(1, int(y - 2 * u)), x : x + w]
        if edge or w < 34 * u or not band.size or band.any(axis=0).mean() > 0.25:
            continue
        top = y - 38 * u
        for word in labels.words:
            if word[2] > x + 2 * u and word[0] < x + w - 2 * u and word[1] < y - 4 * u:
                top = max(top, word[3] + u)
        for other in rules:
            if other[1] < y - 8 * u and _overlap(x, x + w, other[0], other[0] + other[2]) > 0.2:
                top = max(top, other[1] + other[3] + u)
        top = max(0.0, top)
        if any(x <= b.x + b.w / 2 <= x + w and top - 8 * u <= b.y + b.h / 2 <= y for b in small):
            continue  # the rule under a tick box
        if y - top >= 11 * u:
            lines.append(Box(x, top, w, y + h - top, "line"))
    lines.sort(key=lambda b: (b.bottom, b.x))

    labels.boxes = [*small, *cells, *lines]
    kept: list[Box] = []
    for line in lines:
        label = labels.beside(line, "left") or labels.above(line) or labels.below(line)
        line.label = "" if label and any(f.label == label and f.kind == "line" and abs(f.x - line.x) < 6 * u for f in kept[-1:]) else label
        previous = next(
            (p for p in reversed(kept) if abs(p.x - line.x) < 8 * u and abs(p.right - line.right) < 8 * u and 0 < line.bottom - p.bottom < 46 * u),
            None,
        )
        # A wide line with no label keeps the answer above going. By itself it just splits sections.
        if not line.label and line.w > 0.45 * width:
            if previous:
                previous.h = line.bottom - previous.y
            continue
        kept.append(line)
    fields += kept

    answers = []
    for cell in cells:
        if any(f.kind != "cell" and cell.covers(f.x + f.w / 2, f.y + f.h / 2) for f in [*small, *kept] if f is not cell):
            continue  # a frame around other answers
        if any(o is not cell and cell.covers(o.x + o.w / 2, o.y + o.h / 2) and o.w * o.h < 0.8 * cell.w * cell.h for o in cells):
            continue
        text = labels.inside(cell)
        if not text:
            answers.append(replace(cell, x=cell.x + u, y=cell.y + u, w=cell.w - 2 * u, h=cell.h - 2 * u))
            continue
        label = labels.join(text)
        if any(
            0 <= o.y - cell.bottom < 5 * u and abs(o.x - cell.x) < 4 * u and abs(o.w - cell.w) < 4 * u and not labels.inside(o)
            for o in cells
        ):
            headers.append((cell, label))  # a heading over a column of answers
            continue
        if any(
            0 <= o.x - cell.right < 5 * u and abs(o.y - cell.y) < 4 * u and abs(o.h - cell.h) < 4 * u and not labels.inside(o)
            for o in cells
        ) or (cell.w < 34 * u and re.fullmatch(r"#?\d{1,3}[.)]?", label)):
            headers.append((cell, label))  # a heading beside its answer, or a line number
            continue
        right, bottom = max(w[2] for w in text), max(w[3] for w in text)
        if bottom <= cell.y + 0.62 * cell.h and cell.bottom - bottom >= 11 * u:
            answers.append(replace(cell, y=bottom + u, h=cell.bottom - bottom - 2 * u, x=cell.x + u, w=cell.w - 2 * u, label=label))
        elif right <= cell.x + 0.6 * cell.w and cell.right - right >= 34 * u and cell.h <= 60 * u:
            answers.append(replace(cell, x=right + 3 * u, w=cell.right - right - 4 * u, y=cell.y + u, h=cell.h - 2 * u, label=label))
        else:
            headers.append((cell, label))
    labels.boxes = [*small, *kept, *answers]
    _table_labels([a for a in answers if a.kind == "cell"], headers, u)
    for answer in answers:
        answer.label = answer.label or labels.beside(answer, "left") or labels.above(answer) or labels.below(answer)
    fields += answers
    for box in small:
        box.label = labels.beside(box, "right", 24) or labels.beside(box, "left", 24) or labels.above(box)

    fields.sort(key=lambda b: b.y + b.h / 2)
    ordered: list[Box] = []
    while fields:
        middle = fields[0].y + fields[0].h / 2
        row = [b for b in fields if b.y + b.h / 2 - middle < 9 * u]
        ordered += sorted(row, key=lambda b: b.x)
        fields = fields[len(row) :]
    return [
        {
            "label": box.label or f"Field {number}",
            "type": "checkbox" if box.kind == "check" else guess_type(box.label),
            "box": _fraction(box, width, height),
        }
        for number, box in enumerate(ordered[:MAX_FIELDS], 1)
    ]


def _fraction(box: Box, width: float, height: float) -> list[float]:
    x, y = min(max(box.x / width, 0), 0.99), min(max(box.y / height, 0), 0.99)
    return [round(v, 5) for v in (x, y, min(max(box.w / width, 0.005), 1 - x), min(max(box.h / height, 0.005), 1 - y))]


def fillable_fields(page) -> list[dict]:
    """Fields of a fillable PDF page, which already states its boxes and names."""
    import fitz

    rect, rotation = page.rect, page.rotation_matrix
    found, words = [], pdf_words(page)
    for widget in page.widgets() or []:
        if widget.field_type == fitz.PDF_WIDGET_TYPE_BUTTON:
            continue  # submit and reset buttons
        area = (widget.rect * rotation).normalize() & fitz.Rect(0, 0, rect.width, rect.height)
        if area.is_empty:
            continue
        check = widget.field_type in {fitz.PDF_WIDGET_TYPE_CHECKBOX, fitz.PDF_WIDGET_TYPE_RADIOBUTTON}
        box = Box(area.x0, area.y0, area.width, area.height, "check" if check else "line")
        name = re.sub(r"(?<=[a-z])(?=[A-Z])|[_.\[\]#]+", " ", (widget.field_name or "").split(".")[-1])
        described = widget.field_label if widget.field_label != widget.field_name else ""
        found.append((box, _clean_label(described or ""), _clean_label(re.sub(r"\s+\d+$", "", name)).capitalize()))
    finder = _Labels(words, [b for b, _, _ in found], rect.width, rect.height, max(rect.width, rect.height) / LONG_SIDE)
    result = []
    for number, (box, described, named) in enumerate(sorted(found, key=lambda f: (round(f[0].y / 8), f[0].x)), 1):
        sides = ("right", "left") if box.kind == "check" else ("left",)
        printed = next((t for t in (finder.beside(box, s, 24 if box.kind == "check" else 90) for s in sides) if t), "")
        if not printed and box.kind != "check":
            printed = finder.above(box) or finder.below(box)
        label = described or printed or named or f"Field {number}"
        result.append(
            {
                "label": label,
                "type": "checkbox" if box.kind == "check" else guess_type(f"{label} {named}"),
                "box": _fraction(box, rect.width, rect.height),
            }
        )
    return result[:MAX_FIELDS]


def pdf_words(page) -> list[Word]:
    import fitz

    rect = page.rect
    words = []
    for x0, y0, x1, y1, text, *_ in page.get_text("words"):
        area = (fitz.Rect(x0, y0, x1, y1) * page.rotation_matrix).normalize()
        # Typed underscores can run right into the label before them.
        match = re.match(r"^(.*?[^_.…])[_.…]{3,}$", text)
        if match:
            area.x1 = area.x0 + area.width * len(match[1]) / len(text)
            text = match[1]
        if re.fullmatch(r"[_.…]+", text):
            continue
        words.append((area.x0 / rect.width, area.y0 / rect.height, area.x1 / rect.width, area.y1 / rect.height, text))
    return words
