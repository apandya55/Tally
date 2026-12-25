"""Record the browser demo: one real-ink pantry form, read by the app on this computer.

    .venv/bin/python tools/make_demo.py --cache ~/.cache/tally-data

The handwriting comes from NIST SD19 (public domain). Values are exactly what the
app suggested, mistakes included. Writes frontend/lib/demo.json and the crops, and
saves the same page as the app's quick test so both show the same handwriting.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "research" / "handwriting"):
    sys.path.insert(0, str(folder))
QUICK_TEST = "quick_test_pantry"
LEFT_OUT = ("pi_notes", "pi_signature")  # long free text does not fit the demo


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=41)
    args = parser.parse_args()
    out = ROOT / "frontend" / "public" / "examples"
    with tempfile.TemporaryDirectory(prefix="tally-demo-") as data:
        os.environ["TALLY_DATA_DIR"] = data
        import real_ink

        pages = real_ink.pages(args.cache / "fields", args.cache / "sd19_field" / "by_field", "test", 1, args.seed, natural_counts=True)
        name, raw, truth = next(iter(pages))
        scan = Image.open(io.BytesIO(raw)).convert("L")
        scan.thumbnail((1700, 2200))  # 200 DPI, a common office scanner setting
        scan.save(ROOT / "samples" / f"{QUICK_TEST}.png", optimize=True)
        (ROOT / "samples" / f"{QUICK_TEST}_truth.json").write_text(json.dumps(truth, indent=2) + "\n")
        import backend.app as app  # after the page is saved: it checks that every sample exists

        _, page = app.expand_upload(f"{name}.jpg", raw)[0]
        aligned = app.align_to_template(Image.open(io.BytesIO(page)).convert("RGB"), truth["template"])
        answers = {f["field_id"]: f["true_value"] for f in truth["fields"]}
        demo = {"page": name, "writer": truth["writer"], "fields": []}
        for path in out.glob("pi-*.webp"):  # other pages use the rest of this folder
            path.unlink()
        for field in app.extract_fields("demo", truth["template"], aligned.image):
            x, y, w, h = field["bbox"]
            s = aligned.image.width / 850
            # Keep the bit where people actually write.
            crop = aligned.image.crop((int(x * s), int((y + 3) * s), int((x + min(w, 330)) * s), int((y + h - 1) * s)))
            kind = field["field_type"]
            if not field["extracted"] or field["field_id"] in LEFT_OUT:
                continue
            crop.thumbnail((660, 160))
            file = f"{field['field_id'].replace('_', '-')}.webp"
            crop.save(out / file, quality=82)
            row = {"id": field["field_id"], "label": field["label"], "kind": kind, "value": field["extracted"], "answer": answers[field["field_id"]],
                   "sure": field["tier"] == "glance", "options": field["options"],
                   "image": f"/examples/{file}", "width": crop.width, "height": crop.height}
            demo["fields"].append(row)
            print("sure" if row["sure"] else "check", row["label"], repr(row["value"]), repr(row["answer"]), row["options"])
        page = aligned.image.convert("L").resize((1360, 1760), Image.Resampling.LANCZOS)
        page.save(out / "form-ink.webp", quality=70)  # the home page
        for row in app.extract_fields("demo", truth["template"], aligned.image):
            print("reading", row["field_id"], row["bbox"], repr(row["extracted"]), row["tier"])
        image = aligned.image.copy()
        image.thumbnail((850, 1100))
        image.save(out / "form.webp", quality=70)
    (ROOT / "frontend" / "lib" / "demo.json").write_text(json.dumps(demo, indent=1) + "\n")


if __name__ == "__main__":
    main()
