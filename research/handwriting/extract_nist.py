"""Cut handwritten digit fields out of NIST Special Database 19 full-page forms.

Input: hsf_page.zip (public domain, 3,669 forms, one writer each), unpacked.
    https://s3.amazonaws.com/nist-srd/SD19/hsf_page.zip

Each form prints the requested digits above every box, so the answer key comes
from the form itself. Machine print is read with Tesseract on ten pages that share a
reference number, and the majority reading becomes the key. Handwriting is never read to build the key.

    python research/handwriting/extract_nist.py --pages ~/.cache/tally-data/sd19_page/hsf_page --out ~/.cache/tally-data/fields
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np

# Every reference number uses the same box layout. Median (x, y, w, h) of the 28
# digit boxes at 300 DPI: three 10-digit boxes, then five rows of five.
ROW_SIZES = (3, 5, 5, 5, 5, 5)
# Box width tells how many digits were requested, which checks the printed key.
DIGITS = {110: 2, 111: 2, 112: 2, 114: 2, 170: 3, 171: 3, 173: 3, 228: 4, 230: 4, 231: 4, 232: 4, 288: 5, 289: 5, 290: 5, 291: 5, 292: 5}
LAYOUT = [
    (226, 748, 586, 85), (880, 752, 585, 86), (1532, 758, 588, 88),
    (226, 908, 110, 81), (462, 910, 171, 82), (760, 912, 231, 83), (1116, 914, 289, 84), (1531, 918, 589, 88),
    (224, 1068, 170, 81), (518, 1070, 232, 82), (878, 1073, 290, 83), (1292, 1076, 588, 87), (2006, 1084, 114, 81),
    (225, 1227, 228, 81), (580, 1230, 291, 82), (995, 1233, 586, 85), (1706, 1240, 111, 81), (1945, 1242, 173, 82),
    (224, 1388, 288, 83), (638, 1390, 586, 86), (1350, 1396, 111, 82), (1587, 1398, 171, 83), (1884, 1402, 232, 84),
    (222, 1548, 586, 86), (934, 1553, 112, 82), (1170, 1554, 171, 83), (1468, 1558, 230, 83), (1824, 1562, 292, 85),
]


def find_boxes(page: np.ndarray) -> list[list[tuple[int, int, int, int]]] | None:
    """Return the 28 digit boxes as rows, left to right, or None if the page does not fit."""
    ink = (page < 128).astype(np.uint8)
    horizontal = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, 90), np.uint8))
    vertical = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((70, 1), np.uint8))
    grid = cv2.dilate(horizontal | vertical, np.ones((7, 7), np.uint8))
    contours, hierarchy = cv2.findContours(grid, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None:
        return None
    found = [cv2.boundingRect(c) for c, h in zip(contours, hierarchy[0], strict=True) if h[3] >= 0]
    # Writing that touches a border hides its box, so match the boxes that were
    # found to the fixed layout and project the rest.
    wanted, seen = [], []
    for x, y, w, h in LAYOUT:
        near = [b for b in found if abs(b[0] - x) < 110 and abs(b[1] - y) < 110 and abs(b[2] - w) < 14 and abs(b[3] - h) < 14]
        if len(near) == 1:
            wanted.append((x + w / 2, y + h / 2))
            seen.append((near[0][0] + near[0][2] / 2, near[0][1] + near[0][3] / 2))
    if len(wanted) < 14:
        return None
    matrix, mask = cv2.estimateAffine2D(np.float32(wanted), np.float32(seen), ransacReprojThreshold=5)
    if matrix is None or mask.sum() < 14:
        return None
    rows, index = [], 0
    for size in ROW_SIZES:
        row = []
        for x, y, w, h in LAYOUT[index : index + size]:
            cx, cy = matrix @ (x + w / 2, y + h / 2, 1)
            row.append((round(cx - w / 2), round(cy - h / 2), w, h))
        rows.append(row)
        index += size
    return rows


def process(job: tuple[str, str, bool]) -> dict:
    import pytesseract

    path, out = Path(job[0]), Path(job[1])
    page = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    rows = find_boxes(page)
    result = {"writer": path.stem, "partition": path.parent.name, "reference": path.stem[-2:], "fields": []}
    if rows is None:
        result["skipped"] = "boxes not found"
        return result
    for r, row in enumerate(rows):
        for c, (x, y, w, h) in enumerate(row):
            name = f"{path.stem}_{r}{c}.png"
            inside = page[y + 2 : y + h - 2, x + 2 : x + w - 2]
            cv2.imwrite(str(out / name), inside)
            printed = ""
            if r and job[2]:  # row 0 is always 0123456789
                above = page[max(0, y - 62) : y - 9, max(0, x - 20) : x + w + 20]
                above = cv2.copyMakeBorder(above, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
                printed = re.sub(r"\D", "", pytesseract.image_to_string(above, config="--psm 7 -c tessedit_char_whitelist=0123456789"))
            result["fields"].append({"row": r, "col": c, "file": name, "printed": printed, "digits": DIGITS.get(w, 6)})
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pages", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    (args.out / "img").mkdir(parents=True, exist_ok=True)
    jobs, seen = [], Counter()
    for path in sorted(args.pages.glob("hsf_*/*.png"), key=lambda p: p.name):
        reference = path.stem[-2:]
        seen[reference] += 1
        # Ten readings of the same machine print are enough for a vote.
        jobs.append((str(path), str(args.out / "img"), seen[reference] <= 10))
    with ProcessPoolExecutor() as pool:
        pages = list(pool.map(process, jobs, chunksize=16))
    votes: dict[tuple[str, int, int], Counter] = defaultdict(Counter)
    for page in pages:
        for f in page["fields"]:
            if f["row"]:
                if len(f["printed"]) == f["digits"]:
                    votes[page["reference"], f["row"], f["col"]][f["printed"]] += 1
    key, weak = {}, []
    for where, counter in votes.items():
        (value, count), total = counter.most_common(1)[0], sum(counter.values())
        if count < 3 or count / total < 0.6:
            weak.append((*where, counter.most_common(3)))
            continue
        key[where] = value
    records = []
    for page in pages:
        for f in page["fields"]:
            truth = "0123456789" if f["row"] == 0 else key.get((page["reference"], f["row"], f["col"]))
            if truth:
                records.append({"writer": page["writer"], "partition": page["partition"], "row": f["row"], "col": f["col"],
                                "file": f["file"], "truth": truth})
    (args.out / "fields.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    skipped = sum("skipped" in p for p in pages)
    print(f"{len(pages)} pages, {skipped} skipped, {len(records)} fields, {len(key)} keys, {len(weak)} unresolved keys")
    print("unresolved:", weak[:10])
    print(Counter(r["partition"] for r in records))


if __name__ == "__main__":
    main()
