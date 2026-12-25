"""The page picture shown in review: one JPEG per form, prepared while the form is read."""

from __future__ import annotations

import io
import json
import threading
from collections import OrderedDict
from collections.abc import Iterable
from typing import Any

import numpy as np
from PIL import Image

from backend.imaging import trim_blank_right
from eval import layouts
from eval.alignment import warp_to_template

PAGE_WIDTH = 1700  # 200 DPI on letter paper: sharp when a strip fills the screen
PAGE_QUALITY = 85
MAX_CACHE_BYTES = 64 * 1024 * 1024  # people run this on 8 GB laptops


class PageCache:
    """Page pictures held in memory only, up to a fixed total size.

    Reading runs ahead of the reviewer, so when the cache is full a page nobody has
    looked at yet is worth more than one already shown, and an earlier page is worth
    more than a later one.
    """

    def __init__(self, limit: int = MAX_CACHE_BYTES):
        self.limit = limit
        self.size = 0
        self._pages: OrderedDict[str, tuple[str, bytes]] = OrderedDict()
        self._shown: OrderedDict[str, None] = OrderedDict()  # oldest first
        self._dropped: set[str] = set()
        self._lock = threading.Lock()

    def get(self, form_id: str, version: str) -> bytes | None:
        with self._lock:
            found = self._pages.get(form_id)
            if found is None or found[0] != version:
                return None
            self._shown[form_id] = None
            self._shown.move_to_end(form_id)
            return found[1]

    def put(self, form_id: str, version: str, picture: bytes, *, ahead: bool = False) -> None:
        """Keep a page. `ahead` means it was prepared before anyone asked to see it."""
        with self._lock:
            if form_id in self._dropped or len(picture) > self.limit:
                return
            self._remove(form_id)
            while self.size + len(picture) > self.limit:
                if self._shown:
                    self._remove(next(iter(self._shown)))
                elif ahead:
                    return
                else:
                    self._remove(next(reversed(self._pages)))
            self._pages[form_id] = (version, picture)
            self.size += len(picture)
            if not ahead:
                self._shown[form_id] = None

    def drop(self, form_ids: Iterable[str]) -> None:
        """Forget pages whose scans are deleted. A page still being prepared is refused later."""
        with self._lock:
            for form_id in form_ids:
                self._dropped.add(form_id)
                self._remove(form_id)

    def _remove(self, form_id: str) -> None:
        found = self._pages.pop(form_id, None)
        self._shown.pop(form_id, None)
        if found:
            self.size -= len(found[1])


PAGES = PageCache()


def is_aligned(quality: dict[str, Any], template_id: str) -> bool:
    """Whether the page picture lines up with the form, so field boxes apply to it."""
    alignment = quality.get("alignment", {})
    return bool(alignment.get("ok") and alignment.get("matrix")) and layouts.find(template_id) is not None


def version(quality: dict[str, Any], template_id: str) -> str:
    """Changes whenever the same scan would give a different picture."""
    if not is_aligned(quality, template_id):
        return "as uploaded"
    alignment = quality["alignment"]
    return json.dumps([template_id, alignment["matrix"], alignment.get("rotation", 0)])


def encode(image: Image.Image) -> bytes:
    import cv2

    pixels = np.asarray(image.convert("RGB"))[:, :, ::-1]
    height, width = pixels.shape[:2]
    if width > PAGE_WIDTH:
        pixels = cv2.resize(pixels, (PAGE_WIDTH, round(height * PAGE_WIDTH / width)), interpolation=cv2.INTER_AREA)
    done, data = cv2.imencode(".jpg", pixels, [cv2.IMWRITE_JPEG_QUALITY, PAGE_QUALITY])
    if not done:
        raise ValueError("The page picture could not be made")
    return data.tobytes()


def draw(raw: bytes, quality: dict[str, Any], template_id: str) -> bytes:
    """Make the page picture again from the scan, with the same warp the reader used."""
    image = Image.open(io.BytesIO(raw)).convert("RGB")
    if is_aligned(quality, template_id):
        alignment = quality["alignment"]
        image = warp_to_template(image, template_id, alignment["matrix"], rotation=alignment.get("rotation", 0))
    return encode(image)


def crop_field(picture: bytes, bbox: list[int], template_size: tuple[int, int], tight: bool) -> bytes:
    """One field from the page picture, as a PNG."""
    image = Image.open(io.BytesIO(picture)).convert("RGB")
    x, y, w, h = bbox
    sx, sy = image.width / template_size[0], image.height / template_size[1]
    left, top, right, bottom = int(x * sx), int(y * sy), int((x + w) * sx), int((y + h) * sy)
    # Show enough around the field to read it, including the label and next row.
    pad_x = max(int(h * sx * 1.2), int(image.width * 0.035))
    pad_y = max(int(h * sy * 1.5), int(image.height * 0.018))
    if tight:  # the field alone, for checking several at once
        pad_x, pad_y = int(h * sy * 0.15), int(h * sy * 0.04)
    crop = image.crop(
        (max(0, left - pad_x), max(0, top - pad_y), min(image.width, right + pad_x), min(image.height, bottom + pad_y))
    )
    if tight:
        crop = trim_blank_right(crop)
    output = io.BytesIO()
    crop.save(output, format="PNG")
    return output.getvalue()
