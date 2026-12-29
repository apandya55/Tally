"""Local OCR adapters and field normalization for Tally.

Optional engines are lazy and fail closed. A missing local engine produces an
unavailable prediction and never downloads a model or invents confidence.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import re
import select
import shlex
import subprocess
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageOps

logger = logging.getLogger(__name__)


@dataclass
class Prediction:
    engine: str
    text: str = ""
    confidence: float = 0.0
    available: bool = True
    note: str = ""
    candidates: list[str] = field(default_factory=list)  # other readings, best first


class OCREngine:
    name = "ocr"

    @property
    def available(self) -> bool:
        return True

    def predict(self, image: Image.Image, field_type: str = "free_text") -> Prediction:
        text, confidence = self.extract(image)
        return Prediction(self.name, text, confidence, self.available)

    def extract(self, image: Image.Image) -> tuple[str, float]:
        raise NotImplementedError


class TesseractEngine(OCREngine):
    """Tesseract via pytesseract, with no-op behavior when unavailable."""

    def __init__(self, psm: int = 7, preprocess: str = "gray"):
        self.name = f"tesseract_{preprocess}"
        self.psm = psm
        self.preprocess = preprocess
        self.pytesseract = None
        try:
            import pytesseract

            configured_command = os.environ.get("TESSERACT_CMD", "").strip()
            if configured_command:
                pytesseract.pytesseract.tesseract_cmd = configured_command
            if pytesseract.get_tesseract_version():
                self.pytesseract = pytesseract
        except Exception as exc:
            logger.info("Tesseract unavailable: %s", type(exc).__name__)

    @property
    def available(self) -> bool:
        return self.pytesseract is not None

    def _prepare(self, image: Image.Image) -> Image.Image:
        prepared = ImageOps.exif_transpose(image).convert("L")
        if self.preprocess == "threshold":
            prepared = prepared.point(lambda pixel: 255 if pixel > 170 else 0)
        return prepared

    def extract(self, image: Image.Image) -> tuple[str, float]:
        if not self.pytesseract:
            return "", 0.0
        try:
            data = self.pytesseract.image_to_data(
                self._prepare(image), config=f"--psm {self.psm}", output_type=self.pytesseract.Output.DICT
            )
            words = [word.strip() for word in data.get("text", []) if word.strip()]
            confidence_values = []
            for raw in data.get("conf", []):
                try:
                    value = float(raw)
                    if value >= 0:
                        confidence_values.append(value / 100.0)
                except (TypeError, ValueError):
                    continue
            return " ".join(words), float(np.mean(confidence_values)) if confidence_values else 0.0
        except Exception as exc:
            logger.info("Tesseract extraction failed: %s", type(exc).__name__)
            return "", 0.0


    def words(self, page: Image.Image) -> list[tuple[float, float, float, float, str]]:
        """Printed words on a whole page, as page fractions."""
        if not self.pytesseract:
            return []
        try:
            data = self.pytesseract.image_to_data(
                page.convert("L"), config="--psm 11", output_type=self.pytesseract.Output.DICT
            )
        except Exception as exc:
            logger.info("Tesseract page reading failed: %s", type(exc).__name__)
            return []
        found = []
        for text, confidence, x, y, w, h in zip(
            *(data[key] for key in ("text", "conf", "left", "top", "width", "height")), strict=True
        ):
            if text.strip() and float(confidence) >= 40:
                found.append((x / page.width, y / page.height, (x + w) / page.width, (y + h) / page.height, text.strip()))
        return found


# dev.sh compiles vision_helper.swift here on macOS.
VISION_HELPER = Path(__file__).resolve().parents[1] / ".venv" / "bin" / "tally-vision-helper"


def default_vision_command() -> list[str]:
    """Configured command, else the helper dev.sh built. TALLY_VISION_COMMAND=off disables it."""
    configured = os.environ.get("TALLY_VISION_COMMAND", "").strip()
    if configured.lower() == "off":
        return []
    if configured:
        return shlex.split(configured)
    return [str(VISION_HELPER)] if os.access(VISION_HELPER, os.X_OK) else []


class AppleVisionEngine(OCREngine):
    """JSON-lines adapter for the local macOS Vision helper."""

    name = "apple_vision"
    timeout = 30.0
    # macOS loads its text models on the first request, which can take half a minute.
    # Giving up on that would silently drop a real answer.
    first_timeout = 180.0
    # On a busy Mac, Vision can fail to load. That process then fails on every picture,
    # so it is replaced, but not straight away: loading again takes a while too.
    retry_after = 20.0
    min_height = 120  # Vision misses small writing; enlarge short crops first.

    def __init__(self, command: list[str] | None = None):
        self.command = default_vision_command() if command is None else command
        self.process = None
        # Threads share this pipe while extracting batches. Without the lock,
        # one form can get another form's text, which would be bad.
        self._lock = threading.Lock()
        self._retry_at = 0.0
        self._start()

    def _start(self):
        self.process = None
        self._answered = False
        self._errors = 0
        if self.command:
            try:
                self.process = subprocess.Popen(
                    self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
                )
            except OSError:
                self.process = None

    @property
    def available(self) -> bool:
        return bool(self.process and self.process.poll() is None)

    def warm_up(self) -> None:
        """Load the text models now, so the first form does not wait for them."""
        if self.command:
            page = Image.new("RGB", (480, 120), "white")
            ImageDraw.Draw(page).text((20, 40), "Tally", fill="black", font_size=40)
            self.predict(page, "name", candidates=True)

    def extract(self, image: Image.Image) -> tuple[str, float]:
        prediction = self.predict(image)
        return prediction.text, prediction.confidence

    def _ask(self, payload: str) -> dict[str, Any]:
        assert self.process and self.process.stdin and self.process.stdout
        self.process.stdin.write(payload.encode() + b"\n")
        self.process.stdin.flush()
        timeout = self.timeout if self._answered else self.first_timeout
        if not select.select([self.process.stdout], [], [], timeout)[0]:
            raise TimeoutError("Vision helper did not answer")
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError("Vision helper stopped")
        row = json.loads(line)
        if "text" in row or "words" in row:
            self._answered = True
            self._errors = 0
            return row
        # The helper answers {} when Vision gave an error. One odd picture can do that.
        self._errors += 1
        if not self._answered or self._errors >= 3:
            self._retry_at = time.monotonic() + self.retry_after
            logger.warning("Apple Vision stopped reading. Tally will start it again in %.0f seconds.", self.retry_after)
            raise RuntimeError("Vision cannot read in this process")
        return row

    def predict(self, image: Image.Image, field_type: str = "free_text", candidates: bool = False) -> Prediction:
        if not self.command:
            return Prediction(self.name, available=False, note="Apple Vision helper is not configured locally.")
        if image.height and image.height < self.min_height:
            factor = min(3, -(-self.min_height // image.height))
            image = image.resize((image.width * factor, image.height * factor), Image.Resampling.LANCZOS)
        payload = _image_payload(image, field_type)
        if candidates:
            payload = json.dumps({**json.loads(payload), "candidates": True})
        with self._lock:
            if not self.available and time.monotonic() >= self._retry_at:
                self._start()
            if not self.available:
                return Prediction(self.name, available=False, note="Apple Vision helper could not start.")
            try:
                row = self._ask(payload)
                others = [str(c) for c in row.get("candidates") or []]
                return Prediction(self.name, str(row.get("text", "")), float(row.get("confidence", 0)), candidates=others)
            except Exception as exc:
                # A late answer cant become the next field's answer.
                self.process.kill()
                self.process.wait()
                return Prediction(self.name, available=False, note=f"Vision helper failed: {type(exc).__name__}")


    def words(self, page: Image.Image) -> list[tuple[float, float, float, float, str]]:
        """Printed words on a whole page, as page fractions."""
        if not self.command:
            return []
        payload = json.dumps({**json.loads(_image_payload(page, "printed")), "words": True})
        with self._lock:
            if not self.available and time.monotonic() >= self._retry_at:
                self._start()
            if not self.available:
                return []
            try:
                rows = self._ask(payload).get("words") or []
                return [(*(float(v) for v in row[:4]), str(row[4])) for row in rows]
            except Exception:
                self.process.kill()
                self.process.wait()
                return []


class LocalVLMEngine(OCREngine):
    """Optional JSON-lines adapter for an offline VLM command."""

    name = "local_vlm"

    def __init__(self, command: str | None = None):
        self.command = command or os.environ.get("TALLY_VLM_COMMAND", "").strip()

    @property
    def available(self) -> bool:
        return bool(self.command)

    def extract(self, image: Image.Image) -> tuple[str, float]:
        prediction = self.predict(image)
        return prediction.text, prediction.confidence

    def predict(self, image: Image.Image, field_type: str = "free_text") -> Prediction:
        if not self.command:
            return Prediction(self.name, available=False, note="Local VLM command is not configured.")
        try:
            result = subprocess.run(self.command.split(), input=_image_payload(image, field_type) + "\n", text=True, capture_output=True, timeout=60)
            result.check_returncode()
            row = json.loads(result.stdout.splitlines()[0])
            return Prediction(self.name, str(row.get("text", "")), float(row.get("confidence", 0)))
        except Exception as exc:
            return Prediction(self.name, available=False, note=f"Local VLM failed: {type(exc).__name__}")


def _image_payload(image: Image.Image, field_type: str) -> str:
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="PNG", compress_level=1)  # it only goes down a pipe
    return json.dumps({"image": base64.b64encode(buffer.getvalue()).decode(), "field_type": field_type})


def normalize_value(value: str | None, field_type: str) -> str:
    text = " ".join(str(value or "").strip().split())
    if field_type in {"phone", "zip", "integer", "digits"}:
        return re.sub(r"\D", "", text.replace("O", "0").replace("o", "0"))
    if field_type == "checkbox":
        return "checked" if text.lower() in {"x", "yes", "y", "true", "1", "checked", "on"} else ""
    if field_type == "date":
        for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%m-%d-%Y", "%m-%d-%y"):
            try:
                return datetime.strptime(text, fmt).date().isoformat()
            except ValueError:
                continue
    return text.lower() if field_type in {"name", "address", "free_text", "email"} else text


# Printed box size/spot in template pixels: 18 square, 2 from the left and centered.
# tools/synth/renderer.py draws it.
CHECKBOX_CHECKED = 0.12
CHECKBOX_EMPTY = 0.08
CHECKBOX_OUTLINE = 0.1


def read_checkbox(crop: Image.Image, scale: float) -> Prediction:
    """Read a printed box by how much ink is inside it. Uncertain boxes stay empty."""
    gray = np.asarray(crop.convert("L"), dtype=np.float32)
    middle = gray.shape[0] / scale / 2
    paper = float(np.percentile(gray, 85))
    inside = gray[
        int((middle - 5) * scale) : int((middle + 5) * scale), int(6 * scale) : int(16 * scale)
    ]
    if paper <= 0 or not inside.size:
        return Prediction("checkbox_ink", available=False, note="Checkbox is outside the page.")
    dark = np.clip(paper - gray, 0, None) / paper
    # No printed outline means this isnt a box. Page is probably misaligned or cropped.
    left, right, top, bottom = 2, 20, middle - 9, middle + 9
    reach = 2.5

    def edge(y0, y1, x0, x1, axis):
        band = dark[max(0, int(y0 * scale)) : int(y1 * scale) + 1, max(0, int(x0 * scale)) : int(x1 * scale) + 1]
        return float(np.median(band.max(axis=axis))) if band.size else 0.0

    sides = [
        edge(top - reach, top + reach, left + 2, right - 2, 0),
        edge(bottom - reach, bottom + reach, left + 2, right - 2, 0),
        edge(top + 2, bottom - 2, left - reach, left + reach, 1),
        edge(top + 2, bottom - 2, right - reach, right + reach, 1),
    ]
    if sorted(sides)[1] < CHECKBOX_OUTLINE:  # one faint side is allowed
        return Prediction("checkbox_ink", "", 0.3, note="No printed box here.")
    ink = float(dark[int((middle - 5) * scale) : int((middle + 5) * scale), int(6 * scale) : int(16 * scale)].mean())
    if ink >= CHECKBOX_CHECKED:
        return Prediction("checkbox_ink", "checked", min(0.95, 0.6 + ink))
    if ink <= CHECKBOX_EMPTY:
        return Prediction("checkbox_ink", "unchecked", 0.9 - ink)
    return Prediction("checkbox_ink", "", 0.3)


def _darkness(gray: np.ndarray) -> np.ndarray:
    paper = max(1.0, float(np.percentile(gray, 85)))
    return np.clip((paper - gray) / paper, 0, 1)


def read_mark(crop: Image.Image, printed: np.ndarray, scale: float, pad: int) -> Prediction:
    """Read a box on an added form by how much darker its inside is than on the blank.

    Both images include pad extra pixels on every side. Works for square or round boxes.
    """
    import cv2

    page, blank = _darkness(np.asarray(crop.convert("L"), np.float32)), _darkness(printed.astype(np.float32))
    height, width = page.shape
    # The outline needs to match the blank or the page didnt line up.
    outline = blank > 0.25
    if outline.sum() >= 12 * scale:
        reach = max(1, round(2 * scale))
        near = cv2.dilate(page, np.ones((2 * reach + 1,) * 2, np.uint8))
        if float(np.median(near[outline])) < CHECKBOX_OUTLINE:
            return Prediction("checkbox_ink", "", 0.3, note="No printed box here.")
    dx, dy = pad + round((width - 2 * pad) * 0.22), pad + round((height - 2 * pad) * 0.22)
    inside = (slice(dy, height - dy), slice(dx, width - dx))
    if not page[inside].size:
        return Prediction("checkbox_ink", available=False, note="Checkbox is outside the page.")
    ink = float(page[inside].mean() - blank[inside].mean())
    if ink >= CHECKBOX_CHECKED:
        return Prediction("checkbox_ink", "checked", min(0.95, 0.6 + ink))
    if ink <= CHECKBOX_EMPTY:
        return Prediction("checkbox_ink", "unchecked", 0.9 - max(0.0, ink))
    return Prediction("checkbox_ink", "", 0.3)


def remove_print(crop: Image.Image, printed: np.ndarray, scale: float) -> tuple[Image.Image, bool]:
    """Take the blank form's own ink out of a field, so only handwriting is read.

    Returns the cleaned crop and whether it could be trusted. Inpainting carries strokes
    across the removed rules instead of cutting them.
    """
    import cv2

    ink = (_darkness(printed.astype(np.float32)) > 0.12).astype(np.uint8)
    if not ink.any():
        return crop, True
    reach = max(1, round(1.3 * scale))
    mask = cv2.dilate(ink, np.ones((2 * reach + 1,) * 2, np.uint8))
    if mask.mean() > 0.5:  # shaded or densely printed; removing it would remove the answer
        return crop, False
    cleaned = cv2.inpaint(np.asarray(crop.convert("RGB")), mask, max(2, reach), cv2.INPAINT_TELEA)
    return Image.fromarray(cleaned), True


MIN_INK_PIXELS = 10  # in template pixels; the least-inked written dev field had 29


def has_ink(crop: Image.Image, scale: float, trim: tuple[int, int] = (4, 6)) -> bool:
    """Whether anything is written in a field, ignoring its ruled line.

    trim is how many template pixels to skip at the top and bottom edge.

    OCR reads the rule, folds and stains in an empty field as characters. This
    only withholds a suggestion; the person reviewing still decides the field.
    """
    try:
        import cv2
    except ImportError:
        return True
    gray = np.asarray(crop.convert("L"), dtype=np.float32)
    size = (max(1, round(gray.shape[1] / scale)), max(1, round(gray.shape[0] / scale)))
    gray = cv2.resize(gray, size, interpolation=cv2.INTER_AREA)[trim[0] : -trim[1]]
    if not gray.size:
        return True
    paper = np.maximum(cv2.GaussianBlur(cv2.dilate(gray, np.ones((9, 9))), (0, 0), 8), 1)
    return int(((paper - gray) / paper > 0.18).sum()) >= MIN_INK_PIXELS
