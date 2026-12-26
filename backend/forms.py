"""Adding a form: turn a blank page into a layout, and share layouts between computers."""

from __future__ import annotations

import base64
import binascii
import json
import re
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from PIL import Image

from backend.extraction import TESSERACT, VISION
from backend.imaging import HEIC_SUFFIXES, expand_upload
from eval import layouts
from eval.alignment import text_anchors
from eval.detect import Word, deskew, detect_fields, fillable_fields, pdf_words

MAX_BLANK_BYTES = 15 * 1024 * 1024
MAX_LAYOUT_BYTES = 24 * 1024 * 1024  # the layout file also has the blank page in it
MAX_BLANK_PAGES = 50
MIN_ANCHORS = 8
FILE_KIND = "tally-layout"


def _page_words(page: Image.Image) -> list[Word]:
    """Printed words on an image of a blank form. Empty when no text engine is ready."""
    return VISION.words(page) or TESSERACT.words(page)


def _open_pdf(raw: bytes):
    try:
        import fitz
    except ImportError as exc:
        raise HTTPException(
            503,
            "PDF blank forms need PyMuPDF. Re-run ./dev.sh to reinstall dependencies, or upload a PNG or JPG of the blank form instead.",
        ) from exc

    try:
        document = fitz.open(stream=raw, filetype="pdf")
    except Exception as exc:
        raise HTTPException(400, "PDF could not be read. Export it again and retry.") from exc
    if document.needs_pass:
        raise HTTPException(400, "This PDF has a password. Save a copy without one and retry.")
    if not 1 <= document.page_count <= MAX_BLANK_PAGES:
        raise HTTPException(400, f"Use a blank form with 1 to {MAX_BLANK_PAGES} pages.")
    return document


def _shared_layout(raw: bytes) -> tuple[Image.Image, dict[str, Any]]:
    try:
        bundle = json.loads(raw)
        if bundle.get("kind") != FILE_KIND:
            raise ValueError("not a layout file")
        blank = base64.b64decode(bundle["blank_png"], validate=True)
    except (ValueError, KeyError, TypeError, AttributeError, binascii.Error, RecursionError) as exc:
        raise HTTPException(400, "This is not a Tally layout file. Choose one exported from Tally.") from exc
    try:
        config = layouts.clean_config(bundle.get("layout"))
    except layouts.LayoutError as exc:
        raise HTTPException(400, f"The layout file has a problem. {exc}") from exc
    ((_, png),) = expand_upload("blank.png", blank)
    return layouts.image_from(png), config


def read_blank(filename: str, raw: bytes, page: int = 1, *, detect: bool = True) -> dict[str, Any]:
    """The blank page at stored size, plus suggested fields."""
    suffix = Path(filename or "").suffix.lower()
    if suffix == ".json":
        if len(raw) > MAX_LAYOUT_BYTES:
            raise HTTPException(413, "The layout file must be under 24 MB.")
        image, config = _shared_layout(raw)
        return {"image": _normalize(image), "page": 1, "page_count": 1, **config}
    if suffix not in {".pdf", ".png", ".jpg", ".jpeg", ".webp", *HEIC_SUFFIXES}:
        raise HTTPException(400, "Use a PDF, PNG, JPG, or WebP of the blank form, or a Tally layout file.")
    if len(raw) > MAX_BLANK_BYTES:
        raise HTTPException(413, "The blank form must be under 15 MB.")
    title, count = "", 1
    if suffix == ".pdf":
        import fitz

        document = _open_pdf(raw)
        count = document.page_count
        if not 1 <= page <= count:
            raise HTTPException(400, f"Choose a page from 1 to {count}.")
        try:
            sheet = document[page - 1]
            zoom = layouts.LONG_SIDE * layouts.BLANK_SCALE / max(sheet.rect.width, sheet.rect.height, 1)
            pixmap = sheet.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
            # Scanned PDFs are basically page pictures. No fields or text, maybe rotated a bit.
            words, fields = pdf_words(sheet), fillable_fields(sheet)
            blank = _normalize(image if words or fields else deskew(image))
            if detect and not fields:
                fields = detect_fields(blank, words or _page_words(blank))
            title = layouts.plain((document.metadata or {}).get("title"), 80)
            if re.search(r"\.(docx?|indd|pages|odt|pdf|xlsx?)\b|^untitled", title, re.I):
                title = ""  # the source file's name, which may not be fit to show
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(400, "PDF page could not be read. Export it again and retry.") from exc
        finally:
            document.close()
    else:
        ((_, clean),) = expand_upload(filename, raw)
        try:
            blank = _normalize(deskew(layouts.image_from(clean).convert("RGB")))
            fields = detect_fields(blank, _page_words(blank)) if detect else []
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(400, "Image could not be read. Upload a readable PNG, JPG, WebP, or PDF.") from exc
    return {"image": blank, "page": page, "page_count": count, "title": title, "quick_check": False, "fields": fields}


def _normalize(image: Image.Image) -> Image.Image:
    try:
        return layouts.normalize_blank(image)
    except layouts.LayoutError as exc:
        raise HTTPException(400, str(exc)) from exc


def warnings_for(blank: Image.Image) -> list[str]:
    import numpy as np

    size = tuple(round(side / layouts.BLANK_SCALE) for side in blank.size)
    if len(text_anchors(np.asarray(blank.convert("L").resize(size, Image.Resampling.LANCZOS)))) < MIN_ANCHORS:
        return ["This page has little printed text, so Tally may not be able to line up scans of it."]
    return []


def shared_file(layout: layouts.CustomLayout) -> bytes:
    bundle = {
        "kind": FILE_KIND,
        "version": 1,
        "layout": layouts.config_of(layout),
        "blank_png": base64.b64encode(layouts.blank_bytes(layout)).decode(),
    }
    return json.dumps(bundle, indent=2, ensure_ascii=False).encode()
