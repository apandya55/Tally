"""Draw printable blank forms for the built-in layouts as vector PDFs.

    .venv/bin/python tools/make_blank_forms.py

Geometry comes from the same template definitions extraction uses.
"""

import sys
from pathlib import Path

import fitz
from PIL import ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.synth.renderer import PRINTED_FONT
from tools.synth.templates import TEMPLATES  # noqa: E402

OUTPUT = ROOT / "frontend" / "public" / "forms"
PT = 72 / 100  # template pixels are 1/100 inch on a letter page


def draw_text(page, x, y, text, size, gray):
    ascent = ImageFont.truetype(str(PRINTED_FONT), size).getmetrics()[0]
    page.insert_text((x * PT, (y + ascent) * PT), text, fontsize=size * PT, fontname="mono", fontfile=str(PRINTED_FONT),
                     color=(gray / 255,) * 3)


def build(template):
    width, height = template.image_size
    document = fitz.open()
    page = document.new_page(width=width * PT, height=height * PT)
    draw_text(page, width // 2 - 200, 12, template.title, 22, 30)
    page.draw_line((20 * PT, 40 * PT), ((width - 20) * PT, 40 * PT), color=(0.63,) * 3, width=0.7)
    for field in template.fields:
        x, y, w, h = (int(v * s) for v, s in zip(field.bbox_frac, (width, height, width, height), strict=True))
        draw_text(page, x, y - 14, field.label + ":", 13, 100)
        page.draw_line((x * PT, (y + h) * PT), ((x + w) * PT, (y + h) * PT), color=(0.7,) * 3, width=0.7)
        if field.field_type == "checkbox":
            size = min(h - 4, 18)
            left, top = x + 2, y + (h - size) // 2
            page.draw_rect(fitz.Rect(left * PT, top * PT, (left + size) * PT, (top + size) * PT),
                           color=(0.31,) * 3, width=0.7)
    document.subset_fonts()
    document.set_metadata({"title": f"{template.title} (blank Tally form)"})
    return document.tobytes(garbage=4, deflate=True, no_new_id=True)


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for template in TEMPLATES.values():
        path = OUTPUT / f"{template.template_id}.pdf"
        path.write_bytes(build(template))
        print(path.relative_to(ROOT), f"{path.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
