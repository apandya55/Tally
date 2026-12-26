"""Generate print-ready US-Letter blank demo forms matching Tally's built-in layouts.

    .venv/bin/python tools/make_sample_forms.py
    .venv/bin/python tools/make_sample_forms.py --out path/to/dir

Each generated PDF matches the exact template coordinates in ``tools/synth/templates.py``
(which ``eval/layouts.py`` and ``backend/forms.py`` align and crop against), so a printed
copy filled in with a pen and photographed or scanned can be dropped straight into Tally
with "Work it out for me" selected:

- ``volunteer_signin.pdf`` -> matches built-in layout ``event_signin``
  (Community Event Sign-In: Event Name, Date, and 4 rows of Name / Phone / ZIP;
  exports one spreadsheet row per person).
- ``client_intake.pdf`` -> matches built-in layout ``pantry_intake``
  (Community Food Pantry - Household Registration: Date, household details,
  headcounts, dietary checkboxes, notes, and signature).

Field labels and rules stay at the exact built-in template coordinates (850x1100 at
72/100 pt per pixel = 612x792 pt, US Letter, 0.425 in outer field margin) so scanned
prints align cleanly with ``eval/models/blanks/*.png``. Titles and printing instructions
stay within 0.5 in (36 pt) margins and leave all writing zones pure white.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

import fitz
from PIL import ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.synth.renderer import PRINTED_FONT  # noqa: E402
from tools.synth.templates import TEMPLATES, FormTemplate  # noqa: E402

PT = 72 / 100  # template pixels are 1/100 inch on a US-Letter (8.5 x 11 in) page
DEFAULT_OUT = ROOT / "samples" / "demo_forms"
MARGIN = 36.0  # 0.5 in margin for titles, cards, and footers

# Calm charcoal / slate print palette that stays crisp on black-and-white copiers.
INK_DARK = (0.11, 0.13, 0.16)
INK_LABEL = (0.28, 0.31, 0.35)
INK_MUTED = (0.38, 0.42, 0.47)
RULE_FIELD = (0.45, 0.48, 0.52)
RULE_LIGHT = (0.72, 0.75, 0.79)
RULE_ACCENT = (0.22, 0.27, 0.33)
CARD_BORDER = (0.76, 0.79, 0.82)
CHECK_STROKE = (0.20, 0.22, 0.25)


@dataclass(frozen=True)
class SampleFormSpec:
    filename: str
    template_id: str
    pdf_title: str
    panel_top: float
    panel_bottom: float
    panel_heading: str
    bullets: tuple[str, ...]
    note: str
    demo_tip: str | None = None


SPECS: tuple[SampleFormSpec, ...] = (
    SampleFormSpec(
        filename="volunteer_signin.pdf",
        template_id="event_signin",
        pdf_title="Volunteer / Event Sign-In Sheet (blank Tally demo form)",
        panel_top=376.0,
        panel_bottom=628.0,
        panel_heading="2-minute live test instructions",
        bullets=(
            "Print at 100% scale (turn off Shrink to Fit) on plain white US Letter paper.",
            "Write in dark blue or black pen inside each line. Use made-up names for demos.",
            "Fill in Event Name, Date, and 2 rows so you can see one spreadsheet row per person.",
            "Scan flat at 200 to 300 DPI, or snap a straight photo in even light with all four corners visible.",
            'Drop the scan into Tally with "Work it out for me" selected, or choose Event sign-in.',
            "Check each answer marked ?, save the sheet, then download Excel or CSV.",
        ),
        note=(
            "Why 4 lines? This sheet matches Tally's built-in Event sign-in layout so it works with zero setup. "
            "For a 10 to 25 line clipboard, upload your own blank sheet under Add a layout."
        ),
        demo_tip=(
            "Privacy note: Tally deletes uploaded scans when review finishes. "
            "Keep real sign-in sheets in a secure folder and delete downloaded copies when you are done."
        ),
    ),
    SampleFormSpec(
        filename="client_intake.pdf",
        template_id="pantry_intake",
        pdf_title="Client / Household Intake Form (blank Tally demo form)",
        panel_top=644.0,
        panel_bottom=748.0,
        panel_heading="Printing and scan tips",
        bullets=(
            "Print at 100% scale on US Letter paper. Write in dark blue or black pen inside each line.",
            "Mark checkboxes with a clear X or check. Use made-up details for live demos.",
            "Drop the scan or flat photo into Tally. It matches Pantry intake automatically.",
        ),
        note="Built-in layout: Pantry intake (16 fields, one spreadsheet row per sheet).",
    ),
)


def _draw_mono(page: fitz.Page, x_px: float, y_px: float, text: str, size_px: int, color: tuple[float, float, float]) -> None:
    """Draw printed monospace text matching the baseline metric used by renderer.py."""
    ascent = ImageFont.truetype(str(PRINTED_FONT), size_px).getmetrics()[0]
    page.insert_text(
        (x_px * PT, (y_px + ascent) * PT),
        text,
        fontsize=size_px * PT,
        fontname="mono",
        fontfile=str(PRINTED_FONT),
        color=color,
    )


def _draw_centered_title(page: fitz.Page, template: FormTemplate, page_width: float) -> None:
    """Render the template title centered inside 0.5 in margins without clipping."""
    max_width = page_width - 2 * MARGIN
    size_px = 20
    while size_px > 12:
        font = ImageFont.truetype(str(PRINTED_FONT), size_px)
        text_width = font.getlength(template.title) * PT
        if text_width <= max_width:
            break
        size_px -= 1
    font = ImageFont.truetype(str(PRINTED_FONT), size_px)
    text_width = font.getlength(template.title) * PT
    x_pt = (page_width - text_width) / 2
    baseline_pt = 34.0
    page.insert_text(
        (x_pt, baseline_pt),
        template.title,
        fontsize=size_px * PT,
        fontname="mono",
        fontfile=str(PRINTED_FONT),
        color=INK_DARK,
    )
    rule_y = 40.5
    page.draw_line((MARGIN, rule_y), (page_width - MARGIN, rule_y), color=RULE_LIGHT, width=0.8)


def _draw_fields(page: fitz.Page, template: FormTemplate) -> None:
    """Draw every field label, rule, and checkbox at the exact built-in template geometry."""
    width, height = template.image_size
    for field in template.fields:
        x, y, w, h = (int(v * s) for v, s in zip(field.bbox_frac, (width, height, width, height), strict=True))
        _draw_mono(page, x, y - 14, field.label + ":", 13, INK_LABEL)
        page.draw_line((x * PT, (y + h) * PT), ((x + w) * PT, (y + h) * PT), color=RULE_FIELD, width=0.8)
        if field.field_type == "checkbox":
            size = min(h - 4, 18)
            left = x + 2
            top = y + (h - size) // 2
            rect = fitz.Rect(left * PT, top * PT, (left + size) * PT, (top + size) * PT)
            page.draw_rect(rect, color=CHECK_STROKE, width=0.95)


def _draw_instructions(page: fitz.Page, spec: SampleFormSpec, page_width: float) -> None:
    """Add legible 10pt+ printing and live-demo instructions below the template fields."""
    card = fitz.Rect(MARGIN, spec.panel_top, page_width - MARGIN, spec.panel_bottom)
    page.draw_rect(card, color=CARD_BORDER, width=0.75)
    page.draw_rect(fitz.Rect(card.x0, card.y0, card.x1, card.y0 + 3.0), color=RULE_ACCENT, fill=RULE_ACCENT, width=0)

    inner_x = card.x0 + 16.0
    inner_w = card.width - 32.0
    is_tall = spec.panel_bottom - spec.panel_top >= 180.0

    heading_size = 11.5 if is_tall else 10.5
    body_size = 10.5 if is_tall else 10.0
    line_step = 15.5 if is_tall else 14.0
    y = card.y0 + (22.0 if is_tall else 18.0)

    page.insert_text((inner_x, y), spec.panel_heading, fontsize=heading_size, fontname="hebo", color=INK_DARK)
    y += 10.0 if is_tall else 6.0

    for bullet in spec.bullets:
        y += 6.0 if is_tall else 3.0
        box_h = 44.0 if is_tall else 28.0
        page.insert_text((inner_x, y + body_size * 0.95), "\u2022", fontsize=body_size, fontname="hebo", color=INK_MUTED)
        rc = page.insert_textbox(
            fitz.Rect(inner_x + 12.0, y, inner_x + inner_w, y + box_h),
            bullet,
            fontsize=body_size,
            fontname="helv",
            color=INK_DARK,
            lineheight=1.22,
        )
        # Measure actual used lines by shrinking the box check against typical line wrap.
        lines = 1 if rc >= box_h - line_step * 1.4 else 2
        y += lines * line_step

    if is_tall:
        note_y = y + 18.0
        note_rect = fitz.Rect(inner_x, note_y, inner_x + inner_w, note_y + 38.0)
        page.insert_textbox(
            note_rect,
            spec.note,
            fontsize=10.0,
            fontname="helv",
            color=INK_MUTED,
            lineheight=1.25,
        )
        if spec.demo_tip:
            tip_y = note_y + 38.0
            page.insert_textbox(
                fitz.Rect(inner_x, tip_y, inner_x + inner_w, card.y1 - 8.0),
                spec.demo_tip,
                fontsize=9.5,
                fontname="helv",
                color=INK_MUTED,
                lineheight=1.22,
            )
    else:
        page.insert_text((inner_x, card.y1 - 10.0), spec.note, fontsize=9.5, fontname="helv", color=INK_MUTED)


def _draw_footer(page: fitz.Page, spec: SampleFormSpec, page_width: float, page_height: float) -> None:
    """Place a quiet single-line layout identifier inside the bottom margin."""
    footer = f"Tally demo sheet  |  Matches built-in layout: {spec.template_id}  |  US Letter (8.5 x 11 in)  |  Print at 100%"
    page.insert_text((MARGIN, page_height - 24.0), footer, fontsize=8.0, fontname="helv", color=INK_MUTED)


def build_pdf(spec: SampleFormSpec) -> bytes:
    """Render one print-ready blank sample form PDF as bytes."""
    template = TEMPLATES[spec.template_id]
    page_width = template.image_size[0] * PT
    page_height = template.image_size[1] * PT

    document = fitz.open()
    page = document.new_page(width=page_width, height=page_height)
    _draw_centered_title(page, template, page_width)
    _draw_fields(page, template)
    _draw_instructions(page, spec, page_width)
    _draw_footer(page, spec, page_width, page_height)

    document.subset_fonts()
    document.set_metadata(
        {
            "title": spec.pdf_title,
            "subject": f"Blank US-Letter printable form aligned with Tally built-in layout '{spec.template_id}'",
            "creator": "Tally tools/make_sample_forms.py",
        }
    )
    return document.tobytes(garbage=4, deflate=True, no_new_id=True)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate US-Letter printable blank demo PDFs matched to Tally's built-in layouts."
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help="Output directory for generated PDFs (default: samples/demo_forms).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    for spec in SPECS:
        path = out_dir / spec.filename
        data = build_pdf(spec)
        path.write_bytes(data)
        try:
            display = path.relative_to(ROOT)
        except ValueError:
            display = path
        print(f"{display}  ({len(data) / 1024:.1f} KB, layout={spec.template_id}, 1 page US Letter)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
