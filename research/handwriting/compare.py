"""Score OCR engines on genuine handwriting: NIST SD19 digit fields from unseen writers.

    python research/handwriting/compare.py --fields ~/.cache/tally-data/fields --sample 1500 --json docs/results/nist-fields.json

Every engine sees the same field crops with the app's own settings. Tesseract and
Apple Vision are scored generously: anything that is not a digit is dropped first.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).parent))
from real_ink import SPLITS  # noqa: E402

from eval.handwriting import load_model  # noqa: E402
from eval.pipeline import AppleVisionEngine, TesseractEngine, normalize_value  # noqa: E402


def wilson(right: int, total: int) -> tuple[float, float]:
    if not total:
        return 0.0, 0.0
    z, p = 1.96, right / total
    mid = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * np.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return round(float(mid - half), 4), round(float(mid + half), 4)


def bootstrap(rows: list[dict], engine: str, rounds: int = 1000) -> tuple[float, float]:
    """Resample writers, because fields by one writer are not independent."""
    by_writer = defaultdict(list)
    for row in rows:
        by_writer[row["writer"]].append(row[engine] == row["truth"])
    groups = [(sum(v), len(v)) for v in by_writer.values()]
    rng = np.random.default_rng(0)
    array = np.array(groups)
    picks = rng.integers(0, len(array), (rounds, len(array)))
    rates = array[picks, 0].sum(1) / array[picks, 1].sum(1)
    return round(float(np.percentile(rates, 2.5)), 4), round(float(np.percentile(rates, 97.5)), 4)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fields", type=Path, required=True)
    parser.add_argument("--splits", nargs="+", default=["test", "seen_prompts"], choices=sorted(SPLITS))
    parser.add_argument("--sample", type=int, default=2000, help="fields per split")
    parser.add_argument("--engines", nargs="+", default=["tesseract", "apple_vision", "tally"])
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    records = [json.loads(line) for line in (args.fields / "fields.jsonl").read_text().splitlines()]
    records = [r for r in records if r["row"]]  # the 0123456789 boxes are the same for everyone
    engines = {}
    if "tesseract" in args.engines:
        engines["tesseract"] = TesseractEngine(psm=7)
    if "apple_vision" in args.engines:
        engines["apple_vision"] = AppleVisionEngine()
    model = load_model() if "tally" in args.engines else None
    report = {}
    for part in args.splits:
        partition, prompts, _ = SPLITS[part]
        pool = [r for r in records if r["partition"] == partition and int(r["writer"][-2:]) in prompts]
        chosen = random.Random(7).sample(pool, min(args.sample, len(pool)))
        rows, spent = [], defaultdict(float)
        for r in chosen:
            gray = cv2.imread(str(args.fields / "img" / r["file"]), cv2.IMREAD_GRAYSCALE)
            row = {"writer": r["writer"], "truth": r["truth"]}
            for name, engine in engines.items():
                start = time.perf_counter()
                row[name] = normalize_value(engine.predict(Image.fromarray(gray), "integer").text, "integer")
                spent[name] += time.perf_counter() - start
            if model:
                start = time.perf_counter()
                row["tally"], _ = model.read(gray, "digits")
                spent["tally"] += time.perf_counter() - start
            rows.append(row)
        report[part] = {"fields": len(rows), "writers": len({r["writer"] for r in rows}), "engines": {}}
        for name in [*engines, *(["tally"] if model else [])]:
            right = sum(r[name] == r["truth"] for r in rows)
            report[part]["engines"][name] = {
                "exact": right, "rate": round(right / len(rows), 4), "ci95_by_writer": bootstrap(rows, name),
                "empty": sum(not r[name] for r in rows), "ms_per_field": round(1000 * spent[name] / len(rows), 1)}
            print(part, name, report[part]["engines"][name], flush=True)
        report[part]["mistakes"] = [r for r in rows if model and r["tally"] != r["truth"]][:40]
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
