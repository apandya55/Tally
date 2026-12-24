"""Fit and test the probability that a reading is right.

    python research/handwriting/calibrate.py fit  --cache ~/.cache/tally-data     # calibration writers only
    python research/handwriting/calibrate.py test --cache ~/.cache/tally-data     # test writers, scored once

Both run real-ink Tally pages through the app's upload, alignment and extraction
code. Nothing about the test writers is used to choose anything.
"""

from __future__ import annotations

import argparse
import io
import json
import multiprocessing
import os
import sys
import tempfile
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
for folder in (ROOT, Path(__file__).parent):
    sys.path.insert(0, str(folder))
TARGET_PRECISION = 0.99
DIGIT_KINDS = ("integer", "zip", "phone", "date")


def collect(cache: Path, split: str, count: int, seed: int, every_opinion: bool = False, workers: int = 1):
    """Read pages with several processes, and return them in page order."""
    jobs = [(cache, split, count, seed, every_opinion, (k, workers)) for k in range(workers)]
    if workers == 1:
        return read_pages(*jobs[0])
    with ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        parts = list(pool.map(read_pages, *zip(*jobs, strict=True)))
    page_rows = sorted((p for _, pages in parts for p in pages), key=lambda p: p["page"])
    place = {p["page"]: i for i, p in enumerate(page_rows)}
    return sorted((r for rows, _ in parts for r in rows), key=lambda r: place[r["page"]]), page_rows


def read_pages(cache: Path, split: str, count: int, seed: int, every_opinion: bool, part: tuple[int, int]):
    """Run pages through the app, keeping the evidence behind every reading.

    every_opinion asks Apple Vision about every number, even those the app would not.
    """
    import real_ink
    from PIL import Image

    import backend.app as app
    from backend import extraction

    rows, page_rows = [], []
    captured: list = []

    def capture(*args):
        reading = original(*args)
        captured.append(reading)
        return reading

    original, extraction.read_field = extraction.read_field, capture
    extraction.ALWAYS_ASK_VISION = every_opinion
    for name, raw, truth in real_ink.pages(cache / "fields", cache / "sd19_field" / "by_field", split, count, seed, part=part):
        started = time.perf_counter()
        _, page = app.expand_upload(f"{name}.jpg", raw)[0]
        aligned = app.align_to_template(Image.open(io.BytesIO(page)).convert("RGB"), truth["template"])
        captured.clear()
        fields = app.extract_fields(name, truth["template"], aligned.image if aligned.ok else None)
        seconds = time.perf_counter() - started
        evidence = list(captured)
        by_id = {f["field_id"]: f for f in truth["fields"]}
        page_rows.append({"page": name, "writer": truth["writer"], "aligned": aligned.ok, "seconds": seconds})
        for field in fields:
            answer = by_id[field["field_id"]]
            kind = field["field_type"]
            found = None
            # Blank fields, and fields only another engine could read, have no score.
            if kind != "checkbox" and evidence:
                reading = evidence.pop(0)
                assert reading.text == field["extracted"], (name, field["field_id"])
                found = reading.evidence
            rows.append({"page": name, "writer": truth["writer"], "condition": truth["difficulty"].split("-")[0], "kind": kind,
                         "source": answer["source"], "truth": answer["true_value"], "read": field["extracted"],
                         "right": same(app, field["extracted"], answer["true_value"], kind),
                         "tier": field["tier"], "bbox": field["bbox"], "confidence": field["confidence"], "aligned": aligned.ok, "evidence": found})
        assert not evidence, (name, evidence)
    extraction.read_field, extraction.ALWAYS_ASK_VISION = original, False
    return rows, page_rows


def same(app, read: str, truth: str, kind: str) -> bool:
    import ocr_benchmark

    if kind == "checkbox":
        return (app.normalize_value(read, kind) or "unchecked") == (truth or "unchecked") and bool(read)
    if kind == "date" and read and truth:  # 5/13 and 5-13 are the same answer
        return read.replace("-", "/").replace(".", "/") == truth.replace("-", "/").replace(".", "/")
    return ocr_benchmark.as_shown(app, read, kind) == ocr_benchmark.as_shown(app, truth, kind)


def without_vision(e):
    from dataclasses import replace

    return replace(e, vision=None)


def fit(cache: Path, count: int, workers: int = 1) -> None:
    from eval.confidence import NAMES, WITHOUT_VISION, WORD_NAMES, WORDS_WITHOUT_VISION

    rows, pages = collect(cache, "calibration", count, seed=600, every_opinion=True, workers=workers)
    rows = [r for r in rows if r["evidence"] is not None]
    has_vision = all(r["evidence"].vision is not None for r in rows)
    assert has_vision, "Fit on macOS with the Vision helper built, so both models can be fitted."
    out = fit_kind([r for r in rows if r["kind"] in DIGIT_KINDS], len(pages), NAMES, WITHOUT_VISION)
    out["words"] = fit_kind([r for r in rows if r["kind"] not in DIGIT_KINDS], len(pages), WORD_NAMES, WORDS_WITHOUT_VISION)
    out["target_precision"] = TARGET_PRECISION
    path = ROOT / "eval" / "models" / "confidence.json"
    path.write_text(json.dumps(out, indent=1) + "\n")
    print("wrote", path, out["fitted_on"], out["words"]["fitted_on"])


def fit_kind(rows: list[dict], pages: int, names: list[str], without_vision: int) -> dict:
    """One model with Apple Vision and one without, and the lowest score that was still 99% right."""
    from sklearn.linear_model import LogisticRegression

    from eval.confidence import features

    y = np.array([r["right"] for r in rows])
    x = np.array([features(r["evidence"]) for r in rows])
    out = {"fitted_on": {"split": "hsf_4, prompts 50-74", "writers": len({r["writer"] for r in rows}), "readings": len(rows),
                         "pages": pages, "accuracy": round(float(y.mean()), 4)}, "features": names}
    for name, columns in (("with_vision", len(names)), ("alone", without_vision)):
        model = LogisticRegression(C=1.0, max_iter=2000).fit(x[:, :columns], y)
        out[name] = {"bias": float(model.intercept_[0]), "weights": [float(v) for v in model.coef_[0]]}
        p = model.predict_proba(x[:, :columns])[:, 1]
        order = np.argsort(-p)
        precision = np.cumsum(y[order]) / np.arange(1, len(y) + 1)
        good = np.where(precision >= TARGET_PRECISION)[0]
        out[name]["glance"] = float(p[order][good[-1]]) if len(good) else 1.0
        out[name]["calibration_coverage"] = round(float((good[-1] + 1) / len(y)), 4) if len(good) else 0.0
        print(name, out[name]["glance"], out[name]["calibration_coverage"])
    return out


def auroc(p: np.ndarray, right: np.ndarray) -> float:
    from sklearn.metrics import roc_auc_score

    return float(roc_auc_score(right, p))


def ece(p: np.ndarray, right: np.ndarray, bins: int = 10) -> float:
    edges = np.quantile(p, np.linspace(0, 1, bins + 1))
    index = np.clip(np.searchsorted(edges, p, side="right") - 1, 0, bins - 1)
    return float(sum((index == b).mean() * abs(p[index == b].mean() - right[index == b].mean()) for b in range(bins) if (index == b).any()))


def interval(rows: list[dict]) -> list[float]:
    """95% bootstrap interval over writers."""
    groups = defaultdict(list)
    for r in rows:
        groups[r["writer"]].append(r["right"])
    g = np.array([(sum(v), len(v)) for v in groups.values()])
    picks = np.random.default_rng(0).integers(0, len(g), (2000, len(g)))
    rates = g[picks, 0].sum(1) / g[picks, 1].sum(1)
    return [round(float(np.percentile(rates, q)), 4) for q in (2.5, 97.5)]


def tally(rows: list[dict]) -> dict:
    n, right = len(rows), sum(r["right"] for r in rows)
    return {"n": n, "right": right, "rate": round(right / n, 4) if n else None, "ci95": interval(rows) if n else None}


def beside(a: list[int], b: list[int]) -> bool:
    """Whether two boxes sit on one line of the form, as on the review screen."""
    small = min(a[3], b[3])
    overlap = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return overlap >= small * 0.5 and abs(a[1] + a[3] - b[1] - b[3]) <= max(small * 0.5, 22)


def fewest_actions(fields: list[dict]) -> int:
    """Actions to check one form when someone accepts whole lines and makes no mistakes.

    Each wrong answer takes one fix. The right ones after it on that line are accepted
    together, and the ones before it one by one. Saving the sheet is one more.
    """
    lines: list[list[dict]] = []
    for field in sorted((f for f in fields if f["tier"] == "check"), key=lambda f: (f["bbox"][1] + f["bbox"][3], f["bbox"][0])):
        line = next((line for line in lines[-3:] if all(beside(field["bbox"], other["bbox"]) for other in line)), None)
        if line is None:
            lines.append(line := [])
        line.append(field)
    actions = 1
    for line in lines:
        right = [f["right"] for f in sorted(line, key=lambda f: f["bbox"][0])]
        last_wrong = max((i for i, ok in enumerate(right) if not ok), default=-1)
        actions += last_wrong + 1 + (last_wrong + 1 < len(right))
    return actions


def test(cache: Path, count: int, out: Path, splits: list[str], workers: int = 1) -> None:
    from eval import confidence

    report = {}
    for part in splits:
        rows, pages = collect(cache, part, count, seed=700, workers=workers)
        words = [r for r in rows if r["evidence"] is not None and r["kind"] not in DIGIT_KINDS]
        sure = [r for r in words if r["tier"] == "glance"]
        written = [r for r in rows if r["kind"] != "checkbox" and r["truth"]]
        digits = [r for r in written if r["kind"] in DIGIT_KINDS]
        scored = [r for r in digits if r["evidence"] is not None]
        right = np.array([r["right"] for r in scored])
        p = np.array([confidence.probability_correct(r["evidence"]) for r in scored])
        alone = np.array([confidence.probability_correct(without_vision(r["evidence"])) for r in scored])
        errors = ~right
        third = np.argsort(p)[: len(p) // 3]
        glance = [r for r in rows if r["tier"] == "glance"]
        by_page = defaultdict(list)
        for r in rows:
            by_page[r["page"]].append(r)
        # One decision per form for the quick check, plus one for each other field.
        before = np.mean([len(v) for v in by_page.values()])
        after = np.mean([sum(r["tier"] == "check" for r in v) + (sum(r["tier"] == "glance" for r in v) > 0) for v in by_page.values()])
        report[part] = {
            "pages": len(pages), "writers": len({p_["writer"] for p_ in pages}), "unaligned_pages": sum(not p_["aligned"] for p_ in pages),
            "pages_read_at_once": workers,
            "seconds_per_page_median": round(float(np.median([p_["seconds"] for p_ in pages])), 2),
            "digit_fields": tally(digits),
            "genuine_digit_fields": tally([r for r in digits if r["source"] == "genuine"]),
            "by_kind": {k: tally([r for r in written if r["kind"] == k]) for k in sorted({r["kind"] for r in written})},
            "by_condition": {c: tally([r for r in digits if r["condition"] == c]) for c in sorted({r["condition"] for r in digits})},
            "word_fields": tally([r for r in written if r["kind"] not in DIGIT_KINDS]),
            "checkboxes": tally([r for r in rows if r["kind"] == "checkbox"]),
            "blank_fields": tally([r for r in rows if r["kind"] != "checkbox" and not r["truth"]]),
            "all_written_fields": tally(written),
            "confidence": {"readings": len(scored), "auroc": round(auroc(p, right), 4), "auroc_without_vision": round(auroc(alone, right), 4),
                           "ece": round(ece(p, right), 4), "errors": int(errors.sum()),
                           "errors_in_lowest_third": int(errors[third].sum()),
                           "digit_glance": tally([r for r in scored if r["tier"] == "glance"]),
                           "word_glance": tally(sure), "word_glance_share": round(len(sure) / len(words), 4)},
            "quick_check": {"fields": len(rows), **{f"glance_{k}": v for k, v in tally(glance).items()},
                            "share_of_fields": round(len(glance) / len(rows), 4),
                            "wrong_by_kind": {k: sum(1 for r in glance if r["kind"] == k and not r["right"]) for k in sorted({r["kind"] for r in glance})},
                            "actions_per_form_before": round(float(before), 2), "actions_per_form_after": round(float(after), 2),
                            "actions_per_form_by_line": round(float(np.mean([fewest_actions(v) for v in by_page.values()])), 2)},
        }
        print(part, json.dumps(report[part], indent=1), flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=["fit", "test"])
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--pages", type=int, default=360)
    parser.add_argument("--splits", nargs="+", default=["test", "seen_prompts"])
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "results" / "real-ink.json")
    parser.add_argument("--workers", type=int, default=1, help="processes; page times are only comparable with 1")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="tally-calibrate-") as data:
        os.environ["TALLY_DATA_DIR"] = data  # never touch the real workspace
        if args.step == "fit":
            fit(args.cache, args.pages, args.workers)
        else:
            test(args.cache, args.pages, args.out, args.splits, args.workers)


if __name__ == "__main__":
    main()
