"""Check the answer key by reading every printed prompt again with a second engine.

Tesseract built the key. Here Apple Vision reads the same machine print on up to
five pages per entry. Entries where the two disagree are dropped for every writer
in every split. Handwriting is never looked at, so this cannot favor any reader.

    python research/handwriting/audit_key.py --fields ~/.cache/tally-data/fields --pages ~/.cache/tally-data/sd19_page/hsf_page
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).parent))
from extract_nist import find_boxes  # noqa: E402

from eval.pipeline import AppleVisionEngine  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fields", type=Path, required=True)
    parser.add_argument("--pages", type=Path, required=True)
    args = parser.parse_args()
    path = args.fields / "fields.jsonl"
    records = [json.loads(line) for line in path.read_text().splitlines()]
    key = {(r["writer"][-2:], r["row"], r["col"]): r["truth"] for r in records if r["row"]}
    vision = AppleVisionEngine()
    assert vision.available, "Needs macOS and the helper dev.sh builds"
    votes, used = defaultdict(Counter), Counter()
    for page_path in sorted(args.pages.glob("hsf_*/*.png"), key=lambda p: p.name):
        reference = page_path.stem[-2:]
        if used[reference] >= 5:
            continue
        page = cv2.imread(str(page_path), cv2.IMREAD_GRAYSCALE)
        rows = find_boxes(page)
        if rows is None:
            continue
        used[reference] += 1
        for r in range(1, 6):
            for c, (x, y, w, _) in enumerate(rows[r]):
                above = page[max(0, y - 62) : y - 9, max(0, x - 20) : x + w + 20]
                above = cv2.copyMakeBorder(above, 40, 40, 60, 60, cv2.BORDER_CONSTANT, value=255)
                text = vision.predict(Image.fromarray(above), "integer").text
                votes[reference, r, c][re.sub(r"\D", "", text.replace("O", "0").replace("l", "1").replace("I", "1"))] += 1
    bad, silent = {}, 0
    for entry, truth in key.items():
        counts = Counter({v: n for v, n in votes[entry].items() if len(v) == len(truth)})
        if not counts:
            silent += 1
            continue
        value, n = counts.most_common(1)[0]
        if value != truth and n >= 2:
            bad[entry] = (truth, value, n)
    kept = [r for r in records if not r["row"] or (r["writer"][-2:], r["row"], r["col"]) not in bad]
    path.write_text("".join(json.dumps(r) + "\n" for r in kept))
    test = sum(int(e[0]) >= 75 for e in bad)
    print(f"{len(key)} entries, {silent} without a second reading, {len(bad)} disagree and were dropped ({test} with test prompts)")
    print(f"{len(records) - len(kept)} of {len(records)} fields removed; mean votes {np.mean([sum(v.values()) for v in votes.values()]):.1f}")
    for entry, what in sorted(bad.items()):
        print(entry, what)


if __name__ == "__main__":
    main()
