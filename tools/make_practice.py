"""Make the workspace's nine practice pages from real NIST handwriting.

    .venv/bin/python tools/make_practice.py --cache ~/.cache/tally-data

Three of each built-in form: a flatbed scan, a phone photo and a low-quality scan.
The answers are made up. Pages come from people whose writing Tally was not trained
on. They are for trying the app, and no accuracy number is measured on them.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "handwriting"))
CONDITIONS = ("scan", "photo", "faint")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=9)
    parser.add_argument("--out", type=Path, default=ROOT / "samples")
    args = parser.parse_args()
    import real_ink

    answers = {}
    pages = real_ink.pages(
        args.cache / "fields", args.cache / "sd19_field" / "by_field", "test", 9, args.seed, natural_counts=True
    )
    for index, (_, raw, truth) in enumerate(pages):
        name = f"practice_{truth['template']}_{CONDITIONS[index // 3]}.png"
        page = Image.open(io.BytesIO(raw)).convert("L")
        page.thumbnail((1700, 2200))
        page.save(args.out / name, optimize=True)
        answers[name] = truth
    (args.out / "practice_answers.json").write_text(json.dumps(answers, indent=1) + "\n")


if __name__ == "__main__":
    main()
