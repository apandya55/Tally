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

Page 1 is the built-in blank that ``tools/make_blank_forms.py`` draws, and page 2 has the
instructions. An earlier version redrew the form with instructions under it. Tally could line
up a filled copy, but often could not tell which form it was.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.make_blank_forms import build as build_blank  # noqa: E402
from tools.synth.templates import TEMPLATES  # noqa: E402

PT = 72 / 100  # template pixels are 1/100 inch on a US-Letter (8.5 x 11 in) page
DEFAULT_OUT = ROOT / "samples" / "demo_forms"
MARGIN = 36.0  # 0.5 in margin for titles, cards, and footers

# Calm charcoal / slate print palette that stays crisp on black-and-white copiers.
INK_DARK = (0.11, 0.13, 0.16)
INK_MUTED = (0.38, 0.42, 0.47)
RULE_ACCENT = (0.22, 0.27, 0.33)
CARD_BORDER = (0.76, 0.79, 0.82)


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
        panel_top=54.0,
        panel_bottom=306.0,
        panel_heading="2-minute live test instructions",
        bullets=(
            "Print page 1 at 100% scale (turn off Shrink to Fit) on plain white US Letter paper.",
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
        panel_top=54.0,
        panel_bottom=158.0,
        panel_heading="Printing and scan tips",
        bullets=(
            "Print page 1 at 100% scale on US Letter. Write in dark blue or black pen inside each line.",
            "Mark checkboxes with a clear X or check. Use made-up details for live demos.",
            "Drop the scan or flat photo into Tally. It matches Pantry intake automatically.",
        ),
        note="Built-in layout: Pantry intake (16 fields, one spreadsheet row per sheet).",
    ),
)


def _draw_instructions(page: fitz.Page, spec: SampleFormSpec, page_width: float) -> None:
    """Add legible 10pt+ printing and live-demo instructions."""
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


def build_pdf(spec: SampleFormSpec) -> bytes:
    """Render one blank sample form as a PDF: the form on page 1, instructions on page 2."""
    template = TEMPLATES[spec.template_id]
    page_width = template.image_size[0] * PT
    page_height = template.image_size[1] * PT

    document = fitz.open(stream=build_blank(template), filetype="pdf")
    _draw_instructions(document.new_page(width=page_width, height=page_height), spec, page_width)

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
        print(f"{display}  ({len(data) / 1024:.1f} KB, layout={spec.template_id}, 2 pages US Letter)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
