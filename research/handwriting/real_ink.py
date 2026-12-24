"""Tally pages filled with real people's handwriting from NIST SD19.

Each page belongs to one writer. What is genuine varies by field, and every answer
records it:

    genuine   the strip exactly as that writer wrote it (ZIP codes, counts)
    joined    two of that writer's strips with a drawn dash between them (phones)
    composed  real characters by writers in the same partition, set on one
              baseline (dates, names, addresses, free text)
    drawn     printed box with a computer-drawn mark

Pages are then degraded as a flatbed scan, a phone photo, or a 100 DPI scan.
"""

from __future__ import annotations

import io
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
for folder in (ROOT, ROOT / "tools", ROOT / "tools" / "synth", Path(__file__).parent):
    sys.path.insert(0, str(folder))
import compose as composing  # noqa: E402
import generate  # noqa: E402
import ocr_benchmark  # noqa: E402
import renderer  # noqa: E402

SCALE = 3  # 300 DPI, the resolution NIST scanned at
CONDITIONS = ("flatbed", "photo", "scan100")


def strip(path: Path) -> np.ndarray:
    """A field's ink without what is left of its printed box."""
    gray = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)[4:-4, 4:-4]
    ink = (gray < 128).astype(np.uint8)
    h, w = ink.shape
    rows = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, max(30, w // 2)), np.uint8))
    cols = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((max(30, int(h * 0.9)), 1), np.uint8))
    cols[:, 6:-6] = 0  # only a vertical line at the very edge can be the box
    gray[cv2.dilate(rows | cols, np.ones((3, 3), np.uint8)) > 0] = 255
    return gray


def trim(gray: np.ndarray) -> np.ndarray:
    ys, xs = np.where(gray < 128)
    return gray[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1] if len(ys) else gray[:1, :1]


# name -> NIST group, prompt numbers, and which half of the loose characters
SPLITS = {"calibration": ("hsf_4", range(50, 75), 0), "test": ("hsf_4", range(75, 100), 1), "seen_prompts": ("hsf_7", range(100), None)}


def writers(fields: Path, partition: str, prompts: range) -> dict[str, dict[int, list[dict]]]:
    """writer -> number of digits -> that writer's fields."""
    out: dict[str, dict[int, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for line in (fields / "fields.jsonl").read_text().splitlines():
        record = json.loads(line)
        if record["partition"] == partition and record["row"] and int(record["writer"][-2:]) in prompts:
            out[record["writer"]][len(record["truth"])].append(record)
    return out


def pages(fields: Path, chars: Path, split: str, count: int, seed: int, natural_counts: bool = False,
          part: tuple[int, int] = (0, 1)):
    """Yield (name, image bytes, truth) in the form tools/ocr_benchmark.py scores.

    NIST's two-digit strips make odd households ("55 people, 47 adults"). For pages people
    look at, natural_counts swaps in believable numbers built from single real digits and
    leaves every other mark on the page alone. Benchmarks keep the genuine strips.

    part is (k, n) for every nth page from page k, so several processes can share the work.
    Each page has its own random seed, so it comes out the same either way.
    """
    partition, prompts, half = SPLITS[split]
    composer = composing.Compose(chars, fields / f"glyphs_{split}.npy", partitions=(partition,), half=half)
    people = writers(fields, partition, prompts)
    order = sorted(people)
    random.Random(seed).shuffle(order)
    layouts = list(generate.TEMPLATES)
    for index in range(part[0], count, part[1]):
        r = random.Random(seed * 100003 + index)
        writer = order[index % len(order)]
        stock = {n: r.sample(rows, len(rows)) for n, rows in people[writer].items()}
        layout, condition = layouts[index % 3], CONDITIONS[(index // 3) % 3]
        template = generate.TEMPLATES[layout]
        values = generate.generate_field_values(layout, r)
        # Form generator draws the boxes. Everything else is copied handwriting.
        # Boxes are always printed, so "blank" just means an empty box here.
        boxes = {}
        for f in template.fields:
            if f.field_type == "checkbox":
                value = values[f.field_id][0] or "unchecked"
                boxes[f.field_id] = values[f.field_id] = (value, False, False, "")
        page = np.array(ocr_benchmark._render_scaled(renderer, template, boxes, r, SCALE).convert("L"))
        truth_fields = []
        for spec in template.fields:
            kind, (value, blank, *_) = spec.field_type, values[spec.field_id]
            source = "drawn" if kind == "checkbox" else "composed"
            ink = None
            if blank and kind != "checkbox":
                value = ""
            elif kind in {"zip", "integer"} and stock.get(5 if kind == "zip" else 2):
                record = stock[5 if kind == "zip" else 2].pop()
                value, ink, source = record["truth"], strip(fields / "img" / record["file"]), "genuine"
            elif kind == "phone" and stock.get(3) and stock.get(4):
                left, right = stock[3].pop(), stock[4].pop()
                a, b = trim(strip(fields / "img" / left["file"])), trim(strip(fields / "img" / right["file"]))
                value, source = f"{left['truth']}-{right['truth']}", "joined"
                h, gap = max(a.shape[0], b.shape[0]) + 4, r.randint(26, 40)
                ink = np.full((h, a.shape[1] + gap + b.shape[1]), 255, np.uint8)
                ink[h - a.shape[0] :, : a.shape[1]] = a
                ink[h - b.shape[0] :, a.shape[1] + gap :] = b
                y = h // 2 + r.randint(-4, 4)
                cv2.line(ink, (a.shape[1] + 7, y), (a.shape[1] + gap - 7, y + r.randint(-3, 3)), 0, 4)
            elif kind not in {"checkbox", "zip", "integer", "phone"}:
                value = "".join(c if c in composing.CHARSET else "x" for c in value.replace("—", "-").replace("×", "x").replace("~", ""))
                ink = composer.draw(value, r)
            else:
                value = value if kind == "checkbox" else ""
            if ink is not None:
                ink = trim(ink)
                x, y, w, h = (int(v * s * SCALE) for v, s in zip(spec.bbox_frac, (850, 1100, 850, 1100), strict=True))
                shrink = min(1.0, (w - 24) / ink.shape[1], (h - 8) / ink.shape[0])
                if shrink < 1:
                    ink = cv2.resize(ink, None, fx=shrink, fy=shrink, interpolation=cv2.INTER_AREA)
                left = x + r.randint(6, max(7, min(60, w - ink.shape[1] - 10)))
                # People write above the line and sometimes right on it.
                top = max(y + 2, y + h - ink.shape[0] - r.randint(2, 26))
                shade = r.randint(20, 95)
                if natural_counts and kind == "integer":
                    # Its own random stream, so the rest of the page does not change.
                    value, source, height = values[spec.field_id][0], "composed", max(ink.shape[0], 40)
                    ink = trim(composer.draw(value, random.Random(f"{seed}-{index}-{spec.field_id}")))
                    ink = cv2.resize(ink, None, fx=height / ink.shape[0], fy=height / ink.shape[0], interpolation=cv2.INTER_AREA)
                region = page[top : top + ink.shape[0], left : left + ink.shape[1]]
                pasted = shade + (255 - shade) * (ink[: region.shape[0], : region.shape[1]].astype(np.float32) / 255)
                page[top : top + ink.shape[0], left : left + ink.shape[1]] = np.minimum(region, pasted.astype(np.uint8))
            truth_fields.append({"field_id": spec.field_id, "field_type": kind, "true_value": value,
                                 "is_blank": not value and kind != "checkbox", "source": source})
        image = Image.fromarray(page).convert("RGB")
        level = r.choice(["easy", "medium", "hard"])
        if condition == "photo":
            image = ocr_benchmark._phone_photo(image, level, r)
        elif condition == "flatbed":
            image = ocr_benchmark._flatbed(image, level, r)
        else:
            image = renderer.apply_degradations(image.resize((850, 1100), Image.Resampling.LANCZOS), level, r)
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=92)
        yield (f"{split}_{index:04d}_{layout}_{condition}_{level}", buffer.getvalue(),
               {"template": layout, "difficulty": f"{condition}-{level}", "writer": writer, "fields": truth_fields})
