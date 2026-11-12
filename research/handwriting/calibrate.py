"""Fit and test the probability that a digit reading is right.

    python research/handwriting/calibrate.py fit  --cache ~/.cache/tally-data     # calibration writers only
    python research/handwriting/calibrate.py test --cache ~/.cache/tally-data     # test writers, scored once

Both run real-ink Tally pages through the app's upload, alignment and extraction
code. Nothing about the test writers is used to choose anything.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
for folder in (ROOT, Path(__file__).parent):
    sys.path.insert(0, str(folder))
TARGET_PRECISION = 0.99
DIGIT_KINDS = ("integer", "zip", "phone", "date")


def collect(cache: Path, split: str, count: int, seed: int):
    """Run pages through the app, keeping the evidence behind every digit reading."""
    import real_ink
    from PIL import Image

    import backend.app as app
    from backend import extraction
    from eval import confidence

    rows, page_rows = [], []
    captured: list = []

    def capture(evidence):
        captured.append(evidence)
        return original(evidence)

    original = confidence.probability_correct
    extraction.probability_correct = capture
    for name, raw, truth in real_ink.pages(cache / "fields", cache / "sd19_field" / "by_field", split, count, seed):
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
            # A field the recognizer could not read falls through to another engine and has no score.
            if kind in DIGIT_KINDS and evidence and evidence[0].text == field["extracted"]:
                found = evidence.pop(0)
            rows.append({"page": name, "writer": truth["writer"], "condition": truth["difficulty"].split("-")[0], "kind": kind,
                         "source": answer["source"], "truth": answer["true_value"], "read": field["extracted"],
                         "right": same(app, field["extracted"], answer["true_value"], kind),
                         "tier": field["tier"], "confidence": field["confidence"], "aligned": aligned.ok, "evidence": found})
        assert not evidence, (name, evidence)
    extraction.probability_correct = original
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


def fit(cache: Path, count: int) -> None:
    from sklearn.linear_model import LogisticRegression

    from eval.confidence import NAMES, WITHOUT_VISION, features

    rows, pages = collect(cache, "calibration", count, seed=600)
    rows = [r for r in rows if r["evidence"] is not None]
    y = np.array([r["right"] for r in rows])
    has_vision = all(r["evidence"].vision is not None for r in rows)
    assert has_vision, "Fit on macOS with the Vision helper built, so both models can be fitted."
    x = np.array([features(r["evidence"]) for r in rows])
    out = {"fitted_on": {"split": "hsf_4, prompts 50-74", "writers": len({r["writer"] for r in rows}), "readings": len(rows),
                         "pages": len(pages), "accuracy": round(float(y.mean()), 4)}, "features": NAMES}
    for name, columns in (("with_vision", len(NAMES)), ("alone", WITHOUT_VISION)):
        model = LogisticRegression(C=1.0, max_iter=2000).fit(x[:, :columns], y)
        out[name] = {"bias": float(model.intercept_[0]), "weights": [float(v) for v in model.coef_[0]]}
        p = model.predict_proba(x[:, :columns])[:, 1]
        order = np.argsort(-p)
        precision = np.cumsum(y[order]) / np.arange(1, len(y) + 1)
        good = np.where(precision >= TARGET_PRECISION)[0]
        out[name]["glance"] = float(p[order][good[-1]]) if len(good) else 1.0
        out[name]["calibration_coverage"] = round(float((good[-1] + 1) / len(y)), 4) if len(good) else 0.0
        print(name, out[name]["glance"], out[name]["calibration_coverage"])
    out["target_precision"] = TARGET_PRECISION
    path = ROOT / "eval" / "models" / "confidence.json"
    path.write_text(json.dumps(out, indent=1) + "\n")
    print("wrote", path, out["fitted_on"])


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


def test(cache: Path, count: int, out: Path, splits: list[str]) -> None:
    from eval import confidence

    report = {}
    for part in splits:
        rows, pages = collect(cache, part, count, seed=700)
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
                           "digit_glance": tally([r for r in scored if r["tier"] == "glance"])},
            "quick_check": {"fields": len(rows), **{f"glance_{k}": v for k, v in tally(glance).items()},
                            "share_of_fields": round(len(glance) / len(rows), 4),
                            "wrong_by_kind": {k: sum(1 for r in glance if r["kind"] == k and not r["right"]) for k in sorted({r["kind"] for r in glance})},
                            "actions_per_form_before": round(float(before), 2), "actions_per_form_after": round(float(after), 2)},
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
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="tally-calibrate-") as data:
        os.environ["TALLY_DATA_DIR"] = data  # never touch the real workspace
        if args.step == "fit":
            fit(args.cache, args.pages)
        else:
            test(args.cache, args.pages, args.out, args.splits)


if __name__ == "__main__":
    main()
