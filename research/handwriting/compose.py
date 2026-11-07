"""Draw strings from real segmented NIST characters (by_field.zip, public domain)."""

from __future__ import annotations

import json
import random
import sys
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from eval.handwriting import CHARSET  # noqa: E402, F401

TRAIN = ("hsf_0", "hsf_1", "hsf_2", "hsf_3")


class Compose:
    """Draw strings from real segmented characters written by training writers."""

    def __init__(self, root: Path, cache: Path, partitions=TRAIN, per_class: int = 800, seed: int = 0, half: int | None = None):
        """Pack the glyphs into one file that every loader process maps, not copies."""
        self.cache = cache
        self.pixels = None
        index_path = cache.with_suffix(".json")
        if not (cache.exists() and index_path.exists()):
            self._pack(root, cache, index_path, partitions, per_class, seed, half)
        self.index = {char: np.array(rows) for char, rows in json.loads(index_path.read_text()).items()}

    @staticmethod
    def _pack(root, cache, index_path, partitions, per_class, seed, half):
        r, files, chunks, index, offset = random.Random(seed), defaultdict(list), [], {}, 0
        for part in partitions:
            for kind in ("digit", "upper", "lower", "const"):
                for folder in (root / part / kind).glob("*"):
                    files[chr(int(folder.name, 16))] += list(folder.glob("*.png"))
        for char, paths in files.items():
            paths.sort()  # NIST sorts by writer, so the two halves dont share people
            if half is not None:
                paths = paths[: len(paths) // 2] if half == 0 else paths[len(paths) // 2 :]
            r.shuffle(paths)
            index[char] = []
            for path in paths[:per_class]:
                g = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
                ys, xs = np.where(g < 128)
                if len(ys) > 20:
                    glyph = g[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
                    chunks.append(glyph.ravel())
                    index[char].append((offset, *glyph.shape))
                    offset += glyph.size
        np.save(cache, np.concatenate(chunks))
        index_path.write_text(json.dumps(index))

    def glyph(self, char: str, r: random.Random) -> np.ndarray | None:
        rows = self.index.get(char)
        if rows is None or not len(rows):
            return None
        if self.pixels is None:
            self.pixels = np.load(self.cache, mmap_mode="r")
        start, h, w = rows[r.randrange(len(rows))]
        return np.asarray(self.pixels[start : start + h * w]).reshape(h, w)

    def __getstate__(self):
        return {**self.__dict__, "pixels": None}

    ASCENT = set("bdfhklt") | set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")
    DESCENT = set("gjpqy")

    def draw(self, text: str, r: random.Random) -> np.ndarray:
        """Return a grayscale strip with the text on one wandering baseline."""
        base, slope, x = 110, r.uniform(-0.03, 0.03), 30
        spacing, height = r.randint(2, 9), r.uniform(44, 62)
        canvas = np.full((190, 80 + 75 * len(text)), 255, np.uint8)
        for char in text:
            y0 = base + slope * x + r.gauss(0, 1.6)
            if char == " ":
                x += r.randint(16, 34)
                continue
            glyph = self.glyph(char, r)
            if glyph is not None:
                tall = height * r.uniform(0.9, 1.1)
                if char.islower() and char not in self.ASCENT:
                    tall *= 0.66 if char not in self.DESCENT else 0.95
                scale = tall / max(glyph.shape[0], 1)
                if char in "ijl1I":
                    scale = min(scale, 2.2)
                w = max(3, min(90, round(glyph.shape[1] * scale)))
                glyph = cv2.resize(glyph, (w, max(6, round(tall))), interpolation=cv2.INTER_AREA)
                y = round(y0 - glyph.shape[0] + (tall * 0.35 if char in self.DESCENT else 0))
                region = canvas[max(0, y) : y + glyph.shape[0], x : x + w]
                part = glyph[: region.shape[0], : region.shape[1]]
                region[: part.shape[0]] = np.minimum(region[: part.shape[0]], part)
                x += w + spacing + r.randint(-3, 3)
                continue
            pen, w = r.randint(3, 6), r.randint(12, 26)
            y = round(y0)
            h = round(height)
            if char == "-":
                cv2.line(canvas, (x, y - h // 2 + r.randint(-5, 5)), (x + w, y - h // 2 + r.randint(-5, 5)), 0, pen)
            elif char == "/":
                cv2.line(canvas, (x, y + r.randint(0, 10)), (x + w, y - h - r.randint(0, 10)), 0, pen)
            elif char in ".,":
                w = 6
                cv2.line(canvas, (x + 3, y - 2), (x + (3 if char == "." else 0), y + (0 if char == "." else 9)), 0, pen)
            elif char in "()":
                sign = -1 if char == "(" else 1
                cv2.ellipse(canvas, (x + (14 if char == "(" else 0), y - h // 2), (13, h // 2 + 6), 0, 90 if char == "(" else -90, 270 if char == "(" else 90, 0, pen)
                w = 15
                del sign
            elif char == "'":
                w = 6
                cv2.line(canvas, (x + 3, y - h), (x + 2, y - h + 10), 0, pen)
            elif char in "&#":
                font = cv2.FONT_HERSHEY_SCRIPT_SIMPLEX
                cv2.putText(canvas, char, (x, y), font, 2.0, 0, pen)
                w = 40
            x += w + spacing + r.randint(0, 4)
        return canvas[:, : x + 30]
