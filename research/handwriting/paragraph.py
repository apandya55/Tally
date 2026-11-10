"""Compare readers on genuine running handwriting: the paragraph box on NIST forms.

Everyone copies the same sentence, so this measures reading of naturally written
words, not vocabulary. Lines are cut by blank rows; character error rate is over the
whole paragraph, ignoring case and punctuation.

Only training partitions contain the paragraph. The recognizer saw these writers'
loose letters, so the comparison leans its way, and Apple Vision still wins clearly.
That is why word fields use Apple Vision when it is available.

    python research/handwriting/paragraph.py --pages ~/.cache/tally-data/sd19_page/hsf_page --forms 120
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
for folder in (ROOT, Path(__file__).parent):
    sys.path.insert(0, str(folder))
from extract_nist import find_boxes  # noqa: E402

from eval.handwriting import load_model  # noqa: E402
from eval.pipeline import AppleVisionEngine, TesseractEngine  # noqa: E402

TEXT = ("We, the People of the United States, in order to form a more perfect Union, establish Justice, insure domestic "
        "Tranquility, provide for the common Defense, promote the general Welfare, and secure the Blessings of Liberty to "
        "ourselves and our posterity, do ordain and establish this CONSTITUTION for the United States of America.")


def plain(text: str) -> str:
    return " ".join(re.sub(r"[^a-z ]", " ", text.lower()).split())


def distance(a, b) -> int:
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        new = [i]
        for j, y in enumerate(b, 1):
            new.append(min(new[-1] + 1, row[j] + 1, row[j - 1] + (x != y)))
        row = new
    return row[-1]


def lines(page: np.ndarray) -> list[np.ndarray] | None:
    """Cut the paragraph box into written lines; None when rows overlap too much to cut."""
    rows = find_boxes(page)
    if rows is None:
        return None
    x, y = rows[5][0][0], rows[5][0][1]
    box = page[y + 705 : y + 1520, x - 5 : x + 2050].copy()  # paragraph is always this far below the digits
    ink = (box < 128).astype(np.uint8)
    frame = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, 300), np.uint8)) | cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((200, 1), np.uint8))
    box[cv2.dilate(frame, np.ones((9, 9), np.uint8)) > 0] = 255
    profile = cv2.GaussianBlur((box < 128).sum(axis=1).astype(np.float32).reshape(-1, 1), (1, 25), 0).ravel()
    level = max(8.0, np.percentile(profile, 90) * 0.18)
    edges = np.flatnonzero(np.diff(np.concatenate([[0], (profile > level).astype(int), [0]])))
    runs = [(a, b) for a, b in edges.reshape(-1, 2) if b - a > 22]
    if not 4 <= len(runs) <= 11 or max(b - a for a, b in runs) > 150:
        return None
    return [box[max(0, a - 14) : b + 14] for a, b in runs]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pages", type=Path, required=True)
    parser.add_argument("--forms", type=int, default=120)
    parser.add_argument("--partition", default="hsf_1")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    model, vision, tesseract = load_model(), AppleVisionEngine(), TesseractEngine(psm=7)
    readers = {
        "tally": lambda g: model.read(g, "free_text")[0],
        "apple_vision": lambda g: vision.predict(Image.fromarray(g), "free_text").text,
        "tesseract": lambda g: tesseract.predict(Image.fromarray(g), "free_text").text,
    }
    target = plain(TEXT)
    scores: dict[str, list[tuple[int, int]]] = {name: [] for name in readers}
    tried = 0
    for path in sorted((args.pages / args.partition).glob("*.png")):
        if len(scores["tally"]) >= args.forms:
            break
        tried += 1
        cut = lines(cv2.imread(str(path), cv2.IMREAD_GRAYSCALE))
        if cut is None:
            continue
        for name, read in readers.items():
            text = plain(" ".join(read(g) for g in cut))
            words = distance(target.split(), text.split())
            scores[name].append((distance(target, text), words))
    out = {"forms": len(scores["tally"]), "forms_tried": tried, "partition": args.partition}
    for name, values in scores.items():
        chars, words = np.array(values).T
        out[name] = {"character_error_rate": round(float(chars.mean() / len(target)), 4), "word_error_rate": round(float(words.mean() / len(target.split())), 4),
                     "median_cer": round(float(np.median(chars) / len(target)), 4)}
    print(json.dumps(out, indent=1))
    if args.json:
        args.json.write_text(json.dumps(out, indent=1) + "\n")


if __name__ == "__main__":
    main()
