"""Turning uploads into clean page images, and checking whether they are usable."""

from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import HTTPException
from PIL import Image, ImageFilter, ImageOps, ImageStat

MAX_BATCH_PAGES = 200
MAX_BATCH_BYTES = 100 * 1024 * 1024
MAX_PDF_PAGE_PIXELS = 12_000_000
# Phones take huge 12-48 MP pics now. Decode them, then cap it around a 300 DPI
# letter page. Bigger just eats memory and batch space.
MAX_IMAGE_DECODE_PIXELS = 60_000_000
MAX_STORED_PAGE_PIXELS = 9_000_000
PDF_RENDER_SCALE = 200 / 72  # 200 DPI


def image_quality(image: Image.Image) -> dict[str, Any]:
    try:
        im = image.convert("L")
        stat = ImageStat.Stat(im)
        edges = im.filter(ImageFilter.FIND_EDGES)
        sharpness = ImageStat.Stat(edges).var[0]
        histogram = im.resize((80, 80)).histogram()
        glare = sum(histogram[251:]) / 6400
        quality_im = im.resize((160, 160))
        edge = max(2, int(min(quality_im.width, quality_im.height) * 0.025))
        border_pixels = [
            quality_im.getpixel((x, y))
            for y in range(quality_im.height)
            for x in range(quality_im.width)
            if x < edge or x >= quality_im.width - edge or y < edge or y >= quality_im.height - edge
        ]
        inner = quality_im.crop((edge, edge, quality_im.width - edge, quality_im.height - edge))
        inner_dark = sum(1 for pixel in inner.get_flattened_data() if pixel < 80) / max(1, inner.width * inner.height)
        border_dark = sum(1 for pixel in border_pixels if pixel < 80) / len(border_pixels)
        issues = []
        if im.width < 500 or im.height < 650:
            issues.append("image is small; retake closer")
        if sharpness < 12 and glare > 0.18:
            issues.append(
                f"image looks blurry and has glare (sharpness {sharpness:.1f}, glare {glare:.0%}); "
                "steady the phone and change angle"
            )
        if border_dark > max(0.025, inner_dark * 1.8):
            issues.append(CROP_GUESS)
        return {
            "ok": not issues,
            "issues": issues,
            "width": im.width,
            "height": im.height,
            "brightness": round(stat.mean[0], 1),
            "sharpness": round(sharpness, 1),
            "glare_ratio": round(glare, 4),
            "edge_dark_ratio": round(border_dark, 4),
        }
    except Exception as exc:
        return {"ok": False, "issues": ["file is not a readable image"], "error": type(exc).__name__}


def image_quality_bytes(raw: bytes):
    try:
        with Image.open(io.BytesIO(raw)) as image:
            return image_quality(image)
    except Exception:
        return {"ok": False, "issues": ["file is not a readable image"]}


CROP_GUESS = "form may be cropped at an edge; retake with all corners visible"
HEIC_SUFFIXES = {".heic", ".heif"}
SIPS = shutil.which("sips", path="/usr/bin")  # comes with macOS


def reads_heic() -> bool:
    return SIPS is not None


def heic_to_jpeg(raw: bytes) -> bytes:
    """Convert an iPhone photo with the Mac's own converter, which only works on files."""
    if not SIPS:
        raise HTTPException(
            400,
            "This computer cannot open iPhone HEIC photos. Convert the photo to JPG "
            "(or set iPhone Camera -> Formats -> Most Compatible) and try again.",
        )
    try:
        if raw[4:8] != b"ftyp":
            raise ValueError("not a HEIC file")
        with tempfile.TemporaryDirectory(prefix="heic-") as folder:
            source, result = Path(folder) / "photo.heic", Path(folder) / "photo.jpg"
            source.write_bytes(raw)
            subprocess.run(
                [SIPS, "-s", "format", "jpeg", "-s", "formatOptions", "95", str(source), "--out", str(result)],
                check=True,
                capture_output=True,
                timeout=60,
            )
            return result.read_bytes()
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise HTTPException(400, "This HEIC photo could not be read. Save it as JPG and try again.") from exc


def expand_upload(
    filename: str, raw: bytes, *, max_pages: int = MAX_BATCH_PAGES, max_output_bytes: int = MAX_BATCH_BYTES
):
    """Return image pages. PDF pages become independent forms in upload order.

    Source filenames are deliberately discarded. They can contain client names,
    addresses, or other sensitive notes entered by a scanner workflow.
    """
    suffix = Path(filename or "form.jpg").suffix.lower()
    if suffix in HEIC_SUFFIXES:
        raw, suffix = heic_to_jpeg(raw), ".jpg"
    if suffix != ".pdf":
        try:
            with Image.open(io.BytesIO(raw)) as source:
                if source.width * source.height > MAX_IMAGE_DECODE_PIXELS:
                    raise HTTPException(413, "Image is too large to decode safely. Use a scan under 60 megapixels.")
                lossy = source.format == "JPEG"
                # Keep the camera angle right for review. Re-encoding also strips
                # EXIF location stuff and other source info.
                oriented = ImageOps.exif_transpose(source).convert("RGB")
                pixels = oriented.width * oriented.height
                if pixels > MAX_STORED_PAGE_PIXELS:
                    ratio = (MAX_STORED_PAGE_PIXELS / pixels) ** 0.5
                    oriented = oriented.resize(
                        (round(oriented.width * ratio), round(oriented.height * ratio)), Image.Resampling.LANCZOS
                    )
                clean = Image.new("RGB", oriented.size)
                clean.paste(oriented)
                buffer = io.BytesIO()
                # Photos can get like 10x bigger as PNG and fill the batch limit fast.
                # Keep lossy photos lossy.
                if lossy:
                    clean.save(buffer, format="JPEG", quality=95, subsampling=0)
                else:
                    clean.save(buffer, format="PNG")
                raw = buffer.getvalue()
                suffix = ".jpg" if lossy else ".png"
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                400, "Image could not be read. Retake the photo or upload a readable PNG, JPG, or WebP."
            ) from exc
        if len(raw) > max_output_bytes:
            raise HTTPException(413, "A batch must be under 100 MB total after processing. Split it into smaller batches.")
        return [(suffix, raw)]
    try:
        import fitz

        document = fitz.open(stream=raw, filetype="pdf")
        try:
            if document.needs_pass:
                raise HTTPException(400, "This PDF has a password. Save a copy without a password and retry.")
            if document.page_count > max_pages:
                raise HTTPException(413, f"A batch can contain at most {MAX_BATCH_PAGES} pages")
            pages = []
            output_size = 0
            max_side = 4096
            for page in document:
                rect = page.rect
                if rect.width <= 0 or rect.height <= 0:
                    raise HTTPException(400, "PDF page has invalid dimensions")
                render_scale = min(
                    PDF_RENDER_SCALE,
                    (MAX_PDF_PAGE_PIXELS / max(rect.width * rect.height, 1)) ** 0.5,
                    max_side / max(rect.width, rect.height),
                )
                pixmap = page.get_pixmap(matrix=fitz.Matrix(render_scale, render_scale), alpha=False)
                page_bytes = pixmap.tobytes("png")
                output_size += len(page_bytes)
                if output_size > max_output_bytes:
                    raise HTTPException(413, "Expanded forms exceed the 100 MB batch limit")
                pages.append((".png", page_bytes))
            if not pages:
                raise ValueError("PDF has no pages")
            return pages
        finally:
            document.close()
    except ImportError as exc:
        raise HTTPException(
            503,
            "PDF uploads need PyMuPDF, which is missing from this Python environment. "
            "Re-run ./dev.sh to reinstall dependencies, or upload PNG or JPG images instead.",
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, "PDF could not be read") from exc


def trim_blank_right(crop: Image.Image) -> Image.Image:
    """Drop empty paper after the writing, so a short answer in a wide field stays large.

    Only the right side is cut, never above, below or before the ink, and the result
    keeps at least twice the field's height.
    """
    gray = np.asarray(crop.convert("L"), dtype=np.float32)
    height, width = gray.shape
    # The label above and line below are printed, not handwriting.
    middle = gray[int(height * 0.2) : int(height * 0.85)]
    if not middle.size:
        return crop
    paper = max(1.0, float(np.percentile(middle, 85)))
    columns = np.where(((paper - middle) / paper > 0.2).sum(axis=0) >= 2)[0]
    if not len(columns):
        return crop
    keep = max(int(height * 2.4), int(columns[-1] + height * 0.5))
    return crop.crop((0, 0, min(width, keep), height))
