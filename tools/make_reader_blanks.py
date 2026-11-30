"""Draw the blank pages that built-in layouts are aligned to and read against.

    .venv/bin/python tools/make_reader_blanks.py

They are drawn at 300 DPI, the resolution the benchmarks use, then stored the way an
added layout's blank is stored.
"""

import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tools", ROOT / "tools" / "synth"):
    sys.path.insert(0, str(folder))

import ocr_benchmark  # noqa: E402
import renderer  # noqa: E402

from eval.layouts import BUILT_IN_BLANKS, normalize_blank  # noqa: E402
from tools.synth.templates import TEMPLATES  # noqa: E402


def main() -> None:
    BUILT_IN_BLANKS.mkdir(parents=True, exist_ok=True)
    for name, template in TEMPLATES.items():
        boxes = {f.field_id: ("unchecked", False, False, "") for f in template.fields if f.field_type == "checkbox"}
        blank = normalize_blank(ocr_benchmark._render_scaled(renderer, template, boxes, random.Random(0), 3)).convert("L")
        blank.save(BUILT_IN_BLANKS / f"{name}.png", optimize=True)
        print(name, blank.size)


if __name__ == "__main__":
    main()
