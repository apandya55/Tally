"""Measure Tally's OCR suggestions against known answers.

Every page goes through the functions an upload uses: expand_upload, then
align_to_template, then _extract_memory. Nothing here simulates predictions.

    .venv/bin/python tools/ocr_benchmark.py --set spotcheck
    .venv/bin/python tools/ocr_benchmark.py --set dev --set heldout --json out.json
    .venv/bin/python tools/ocr_benchmark.py --pages path/to/pages   # your own *.png + *_truth.json

The generated pages use handwriting *fonts*. Scores on them are not evidence
about real handwriting.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import random
import re
import statistics
import sys
import tempfile
import time
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

ROOT = Path(os.environ.get("TALLY_BENCH_ROOT", Path(__file__).resolve().parents[1]))
SAMPLES = ROOT / "samples"
# Keep these seeds fixed or the split changes. "dev" was for tuning.
# We scored "heldout" once and found a bad alignment reject. After fixing that,
# nobody looked at the "final" sets.
GENERATED = {"dev": (101, 18), "heldout": (907, 18), "final": (1907, 18)}
SCAN_SCALE = {"dev300": (102, 9), "heldout300": (908, 9), "final300": (1908, 9)}  # 2550x3300 pages, as a 300 DPI letter scan
PHOTOS = {"devphoto": (103, 9), "heldoutphoto": (909, 9), "finalphoto": (1909, 9)}  # 3024x4032 pages shot at an angle on a dark table
DIGIT_TYPES = {"phone", "zip", "integer"}


def _load_generator():
    sys.path.insert(0, str(ROOT / "tools" / "synth"))
    import generate
    import renderer

    return generate, renderer


def generated_pages(seed: int, count: int, scale: int = 1, photo: bool = False):
    """Yield (name, png bytes, truth) pages, cycling layouts and scan conditions."""
    generate, renderer = _load_generator()
    templates = list(generate.TEMPLATES)
    for index in range(count):
        pair = index % 9
        template_id, difficulty = templates[pair % 3], generate.DIFFICULTIES[pair // 3]
        r = random.Random(seed * 10000 + index)
        template = generate.TEMPLATES[template_id]
        values = generate.generate_field_values(template_id, r)
        image = _render_scaled(renderer, template, values, r, scale)
        # Full-size scans use milder rotation and blur.
        if scale == 1:
            image = renderer.apply_degradations(image, difficulty, r)
        elif photo:
            image = _phone_photo(image, difficulty, r)
        else:
            image = _flatbed(image, difficulty, r)
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG" if photo else "PNG", quality=92)
        truth = {
            "template": template_id,
            "difficulty": difficulty if scale == 1 else f"{'photo' if photo else 'flatbed'}-{difficulty}",
            "fields": [
                {"field_id": f.field_id, "field_type": f.field_type, "true_value": values[f.field_id][0],
                 "is_blank": values[f.field_id][1], "is_corrected": values[f.field_id][2]}
                for f in template.fields
            ],
        }
        yield f"seed{seed}_{index:03d}_{template_id}_{truth['difficulty']}", buffer.getvalue(), truth


def _render_scaled(renderer, template, values, r, scale):
    if scale == 1:
        return renderer.render_form(template, values, r, font_size=20)[0]
    from PIL import Image, ImageDraw

    class Font:
        def __init__(self, font):
            self.font = font

        def getbbox(self, text):
            return tuple(v / scale for v in self.font.getbbox(text))

    class Draw:
        def __init__(self, image):
            self.draw = ImageDraw.Draw(image)

        def _xy(self, xy):
            if xy and isinstance(xy[0], (tuple, list)):
                return [(x * scale, y * scale) for x, y in xy]
            return [v * scale for v in xy]

        def text(self, xy, text, font=None, fill=None):
            self.draw.text(self._xy(xy), text, font=font.font, fill=fill)

        def line(self, xy, fill=None, width=1):
            self.draw.line(self._xy(xy), fill=fill, width=width * scale)

        def rectangle(self, xy, outline=None, width=1):
            self.draw.rectangle(self._xy(xy), outline=outline, width=width * scale)

        def ellipse(self, xy, fill=None):
            self.draw.ellipse(self._xy(xy), fill=fill)

    class Images:
        fromarray = staticmethod(Image.fromarray)

        @staticmethod
        def new(mode, size, color=None):
            return Image.new(mode, (size[0] * scale, size[1] * scale), color)

    class Draws:
        pass

    Draws.Draw = Draw

    saved = renderer._get_font, renderer.Image, renderer.ImageDraw
    original_font = renderer._get_font
    try:
        renderer._get_font = lambda size, *a, **k: Font(original_font(size * scale, *a, **k))
        renderer.Image, renderer.ImageDraw = Images, Draws
        return renderer.render_form(replace(template), values, r, font_size=20)[0]
    finally:
        renderer._get_font, renderer.Image, renderer.ImageDraw = saved


def _flatbed(image, difficulty, r):
    from PIL import Image, ImageFilter

    angle = {"easy": 0.5, "medium": 1.5, "hard": 3.0}[difficulty]
    image = image.rotate(r.uniform(-angle, angle), resample=Image.BICUBIC, fillcolor=(252, 250, 248))
    if difficulty != "easy":
        image = image.filter(ImageFilter.GaussianBlur(1.0 if difficulty == "medium" else 2.0))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality={"easy": 90, "medium": 75, "hard": 55}[difficulty])
    buffer.seek(0)
    return Image.open(buffer).convert("RGB")


def _phone_photo(image, difficulty, r):
    """Place the page on a dark table, tilt it, add a light falloff, and compress it."""
    import cv2
    import numpy as np
    from PIL import Image

    tilt = {"easy": 0.02, "medium": 0.05, "hard": 0.09}[difficulty]
    width, height = 3024, 4032
    page = np.array(image)
    h, w = page.shape[:2]
    fit = 0.9 * min(width / w, height / h)
    left, top = (width - w * fit) / 2, (height - h * fit) / 2
    corners = [(left, top), (width - left, top), (width - left, height - top), (left, height - top)]
    jitter = lambda v: v + r.uniform(-tilt, tilt) * width  # noqa: E731
    target = np.float32([(jitter(x), jitter(y)) for x, y in corners])
    matrix = cv2.getPerspectiveTransform(np.float32([(0, 0), (w, 0), (w, h), (0, h)]), target)
    out = cv2.warpPerspective(page, matrix, (width, height), flags=cv2.INTER_AREA, borderValue=(92, 74, 58))
    falloff = np.linspace(1.0, 1.0 - {"easy": 0.1, "medium": 0.22, "hard": 0.35}[difficulty], width)[None, :, None]
    out = np.clip(out * falloff, 0, 255).astype(np.uint8)
    out = cv2.GaussianBlur(out, (0, 0), {"easy": 0.6, "medium": 1.4, "hard": 2.4}[difficulty])
    buffer = io.BytesIO()
    Image.fromarray(out).save(buffer, format="JPEG", quality=85)
    return Image.open(io.BytesIO(buffer.getvalue())).convert("RGB")


def directory_pages(directory: Path, pattern: str = "*"):
    for truth_path in sorted(directory.glob(f"{pattern}_truth.json")):
        truth = json.loads(truth_path.read_text())
        image = truth_path.with_name(truth_path.name.replace("_truth.json", ".png"))
        yield image.stem, image.read_bytes(), truth


def pages_for(name: str):
    if name == "spotcheck":  # the three survey pages from the earlier spot check
        return directory_pages(SAMPLES, "survey_8q_*")
    if name == "samples":
        return directory_pages(SAMPLES)
    if name in GENERATED:
        return generated_pages(*GENERATED[name])
    if name in SCAN_SCALE:
        seed, count = SCAN_SCALE[name]
        return generated_pages(seed, count, scale=3)
    if name in PHOTOS:
        seed, count = PHOTOS[name]
        return generated_pages(seed, count, scale=3, photo=True)
    raise SystemExit(f"Unknown set: {name}")


def loose(value: str) -> str:
    """Ignore case, spaces and punctuation; reported beside the strict score."""
    return re.sub(r"[^a-z0-9]", "", (value or "").lower())


def as_shown(app, value: str, kind: str) -> str:
    """Normalize only harmless formatting. The raw value is what gets exported.

    The app's own normalize_value maps "ae oe" to "0" by dropping letters, so it
    would score text a reviewer must retype as correct.
    """
    text = " ".join((value or "").split())
    if kind in DIGIT_TYPES:
        return re.sub(r"[\s().\-]", "", text)
    if kind == "date":
        return app.normalize_value(text.replace(" ", ""), kind)
    return text.casefold()


def edit_distance(a: str, b: str) -> int:
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        new = [i]
        for j, y in enumerate(b, 1):
            new.append(min(new[-1] + 1, row[j] + 1, row[j - 1] + (x != y)))
        row = new
    return row[-1]


def score_page(app, name: str, raw: bytes, truth: dict) -> dict:
    from PIL import Image

    started = time.perf_counter()
    suffix = ".jpg" if raw[:2] == b"\xff\xd8" else ".png"
    try:
        _, page = app.expand_upload(f"{name}{suffix}", raw)[0]
    except app.HTTPException:
        page = None  # the app refused the upload, so nothing is extracted
    if page is None:
        aligned = app.align_to_template(Image.new("RGB", (850, 1100), "white"), truth["template"])
    else:
        aligned = app.align_to_template(Image.open(io.BytesIO(page)).convert("RGB"), truth["template"])
    extracted = app.extract_fields(name, truth["template"], aligned.image if aligned.ok else None)
    seconds = time.perf_counter() - started
    by_id = {field["field_id"]: field for field in extracted}
    rows = []
    for field in truth["fields"]:
        predicted = by_id[field["field_id"]]["extracted"]
        kind, value = field["field_type"], field["true_value"]
        blank = field["is_blank"] or not value
        target = "" if blank else value
        app_match = app.normalize_value(predicted, kind) == app.normalize_value(target, kind)
        strict_target, strict_pred = as_shown(app, target, kind), as_shown(app, predicted, kind)
        if kind == "checkbox":
            # An empty box and no box both mean no check mark.
            strict_target = "checked" if strict_target == "checked" else ""
            strict_pred = app.normalize_value(predicted, kind)
        rows.append({
            "field_id": field["field_id"], "type": kind, "truth": target, "predicted": predicted,
            "blank": blank, "unchecked": kind == "checkbox" and not blank and value == "unchecked",
            "corrected": bool(field.get("is_corrected")),
            "match": strict_pred == strict_target,
            "app_normalized_match": app_match,
            "loose": loose(predicted) == loose(target),
            "empty": not predicted.strip(),
            "distance": edit_distance(predicted, target),
            "confidence": round(by_id[field["field_id"]]["confidence"], 3),
        })
    return {"page": name, "template": truth["template"], "condition": truth.get("difficulty", "unlabelled"),
            "rejected": page is None, "aligned": aligned.ok, "inliers": aligned.inliers, "seconds": round(seconds, 2), "fields": rows}


def summarize(pages: list[dict]) -> dict:
    fields = [dict(f, aligned=p["aligned"], condition=p["condition"], template=p["template"])
              for p in pages for f in p["fields"]]
    # These are two different groups: handwriting and printed boxes.
    written = [f for f in fields if f["type"] != "checkbox" and not f["blank"]]
    blanks = [f for f in fields if f["type"] != "checkbox" and f["blank"]]
    checked = [f for f in fields if f["type"] == "checkbox" and f["truth"] == "checked"]
    empty_boxes = [f for f in fields if f["type"] == "checkbox" and f["truth"] != "checked"]

    def rate(rows, key="match"):
        return {"n": len(rows), "match": sum(r[key] for r in rows)}

    def group(rows, key):
        out = defaultdict(list)
        for r in rows:
            out[r[key]].append(r)
        return {k: dict(rate(v), empty=sum(r["empty"] for r in v),
                        wrong=sum(not r["match"] and not r["empty"] for r in v)) for k, v in sorted(out.items())}

    chars = sum(len(f["truth"]) for f in written)
    chars_done = sum(len(f["truth"]) for f in written if f["match"])
    ranked = sorted(written, key=lambda f: f["confidence"])
    nonblank = written + [f for f in fields if f["type"] == "checkbox" and not f["blank"]]
    return {
        "pages": len(pages), "rejected_uploads": sum(p["rejected"] for p in pages), "alignment_failures": sum(not p["aligned"] for p in pages),
        "seconds_per_page_median": round(statistics.median(p["seconds"] for p in pages), 2),
        "written_fields": dict(rate(written), loose=sum(f["loose"] for f in written),
                               empty=sum(f["empty"] for f in written),
                               wrong=sum(not f["match"] and not f["empty"] for f in written)),
        "written_on_aligned_pages": rate([f for f in written if f["aligned"]]),
        "nonblank_including_boxes": rate(nonblank),
        "nonblank_app_normalization": rate(nonblank, "app_normalized_match"),
        "blank_fields_left_blank": rate(blanks),
        "checked_boxes": rate(checked), "unchecked_or_absent_boxes": rate(empty_boxes),
        "struck_through": rate([f for f in written if f["corrected"]]),
        "characters": {"total": chars, "in_exact_fields": chars_done},
        "by_type": group(written, "type"), "by_condition": group(written, "condition"),
        "by_layout": group(written, "template"),
        "lowest_confidence_third_errors": {
            "errors_total": sum(not f["match"] for f in written),
            "errors_in_lowest_third": sum(not f["match"] for f in ranked[: len(ranked) // 3]),
        },
    }


def show(name: str, s: dict):
    def pct(d):
        return f"{d['match']}/{d['n']}" + (f" ({d['match'] / d['n']:.0%})" if d["n"] else "")

    w = s["written_fields"]
    print(f"\n== {name}: {s['pages']} pages, {s['rejected_uploads']} rejected, {s['alignment_failures']} alignment failures, "
          f"{s['seconds_per_page_median']}s/page")
    print(f"  written fields exact {pct(w)} | loose {w['loose']} | empty {w['empty']} | wrong {w['wrong']}")
    print(f"  on aligned pages {pct(s['written_on_aligned_pages'])} | struck through {pct(s['struck_through'])}")
    print(f"  nonblank incl. boxes {pct(s['nonblank_including_boxes'])}, "
          f"with the app's looser normalization {pct(s['nonblank_app_normalization'])} | blanks left blank {pct(s['blank_fields_left_blank'])}")
    print(f"  checked boxes {pct(s['checked_boxes'])} | unchecked/absent {pct(s['unchecked_or_absent_boxes'])}")
    c = s["characters"]
    print(f"  characters inside exact fields {c['in_exact_fields']}/{c['total']} "
          f"({c['in_exact_fields'] / max(1, c['total']):.0%})")
    for label in ("by_type", "by_condition", "by_layout"):
        print(f"  {label}: " + "; ".join(f"{k} {v['match']}/{v['n']} (empty {v['empty']}, wrong {v['wrong']})"
                                          for k, v in s[label].items()))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--set", action="append", default=[], help="spotcheck, samples, or dev/heldout/final, each with an optional 300 or photo suffix")
    parser.add_argument("--pages", type=Path, action="append", default=[], help="directory of *.png with *_truth.json")
    parser.add_argument("--json", type=Path, help="write every prediction and the summaries here")
    args = parser.parse_args()
    report = {"engines": {}, "sets": {}}
    with tempfile.TemporaryDirectory(prefix="tally-ocr-bench-") as data:
        os.environ["TALLY_DATA_DIR"] = data  # never touch the real workspace
        sys.path.insert(0, str(ROOT))
        import backend.app as app

        report["engines"] = {"handwriting_model": app.HANDWRITING is not None, "apple_vision": app.VISION.available,
                             "tesseract": app.TESSERACT.available}
        print("engines:", report["engines"])
        jobs = [(n, pages_for(n)) for n in args.set] + [(str(d), directory_pages(d)) for d in args.pages]
        for name, source in jobs or [("spotcheck", pages_for("spotcheck"))]:
            pages = [score_page(app, *page) for page in source]
            summary = summarize(pages)
            report["sets"][name] = {"summary": summary, "pages": pages}
            show(name, summary)
            wrong = Counter(f["type"] for p in pages for f in p["fields"] if not f["match"] and not f["blank"])
            print("  most corrections:", wrong.most_common(5))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=1))
        print("wrote", args.json)


if __name__ == "__main__":
    main()
