"""Measure forms a person added, on the same real-ink pages as the built-in layouts.

    .venv/bin/python research/handwriting/added_layouts.py --cache ~/.cache/tally-data --pages 500

The three built-in blanks are saved as if someone had added them: alignment and reading
then use only the blank picture and the boxes. Boxes are placed as a person would, around
the writing space or the printed square. Finding the boxes is not part of this test.
"""

import argparse
import json
import os
import random
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
for folder in (ROOT, ROOT / "tools", ROOT / "tools" / "synth", Path(__file__).parent):
    sys.path.insert(0, str(folder))


def add_built_ins() -> dict[str, str]:
    import ocr_benchmark
    import real_ink
    import renderer

    from eval import layouts
    from tools.synth.templates import TEMPLATES

    added = {}
    for name, template in TEMPLATES.items():
        width, height = template.image_size
        fields = []
        for f in template.fields:
            x, y, w, h = f.bbox_frac
            kind = f.field_type if f.field_type in layouts.FIELD_TYPES else "free_text"
            if kind == "checkbox":
                top, size = int(y * height), min(int(h * height) - 4, 18)
                x, y, w, h = (int(x * width) + 2) / width, (top + (int(h * height) - size) // 2) / height, size / width, size / height
            fields.append({"id": f.field_id, "label": f.label, "type": kind, "box": [x, y, w, h]})
        boxes = {f.field_id: ("unchecked", False, False, "") for f in template.fields if f.field_type == "checkbox"}
        blank = ocr_benchmark._render_scaled(renderer, template, boxes, random.Random(0), real_ink.SCALE)
        added[name] = layouts.create({"title": template.title, "quick_check": True, "fields": fields}, blank).template_id
    return added


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--pages", type=int, default=500)
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "results" / "added-layouts.json")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="tally-added-") as data:
        os.environ["TALLY_DATA_DIR"] = data
        import calibrate

        import backend.app as app

        added = add_built_ins()
        align, extract = app.align_to_template, app.extract_fields
        app.align_to_template = lambda image, template: align(image, added[template])
        app.extract_fields = lambda form, template, image: extract(form, added[template], image)
        rows, pages = calibrate.collect(args.cache, "test", args.pages, seed=700)
    written = [r for r in rows if r["kind"] != "checkbox" and r["truth"]]
    digits = [r for r in written if r["kind"] in calibrate.DIGIT_KINDS]
    glance = [r for r in rows if r["tier"] == "glance"]
    report = {
        "pages": len(pages),
        "writers": len({p["writer"] for p in pages}),
        "unaligned_pages": sum(not p["aligned"] for p in pages),
        "seconds_per_page_median": round(float(np.median([p["seconds"] for p in pages])), 2),
        "digit_fields": calibrate.tally(digits),
        "by_condition": {c: calibrate.tally([r for r in digits if r["condition"] == c]) for c in sorted({r["condition"] for r in digits})},
        "word_fields": calibrate.tally([r for r in written if r["kind"] not in calibrate.DIGIT_KINDS]),
        "checkboxes": calibrate.tally([r for r in rows if r["kind"] == "checkbox"]),
        "blank_fields": calibrate.tally([r for r in rows if r["kind"] != "checkbox" and not r["truth"]]),
        "quick_check": {
            **{f"glance_{k}": v for k, v in calibrate.tally(glance).items()},
            "share_of_fields": round(len(glance) / len(rows), 4),
            "wrong_by_kind": {k: sum(1 for r in glance if r["kind"] == k and not r["right"]) for k in sorted({r["kind"] for r in glance})},
        },
    }
    print(json.dumps(report, indent=1))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1) + "\n")


if __name__ == "__main__":
    main()
