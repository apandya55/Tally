"""Small local handwriting recognizer: preprocessing, CTC decoding and confidence.

The network is a fully convolutional CTC model trained in research/handwriting
on NIST Special Database 19 (public domain). It runs through OpenCV's DNN module,
so the app needs no extra runtime dependency.
"""

from __future__ import annotations

import json
import logging
import math
import re
import threading
from datetime import date
from functools import lru_cache
from pathlib import Path

import numpy as np

logger = logging.getLogger("tally")
MODEL_DIR = Path(__file__).resolve().parent / "models"
HEIGHT = 40
INK_HEIGHT = 30
MAX_WIDTH = 768
MIN_WIDTH = 64
CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-/().,'&# "
BLANK = 0  # CTC blank; character i is class i + 1

# Allowed characters for each field type. Decoding stays inside this set.
ALLOWED = {
    "digits": "0123456789",
    "integer": "0123456789",
    "zip": "0123456789-",
    "phone": "0123456789-(). ",
    "date": "0123456789-/.",
}


def ink_map(gray: np.ndarray) -> np.ndarray:
    """Return 0..1 ink strength, flattening paper color and lighting."""
    import cv2

    gray = np.asarray(gray, dtype=np.float32)
    kernel = max(9, int(gray.shape[0] * 0.2) | 1)
    paper = cv2.dilate(gray, np.ones((kernel, kernel), np.uint8))
    paper = np.maximum(cv2.GaussianBlur(paper, (0, 0), kernel * 0.8), 1)
    ink = np.clip((paper - gray) / paper, 0, 1)
    peak = float(np.percentile(ink[ink > 0.15], 90)) if (ink > 0.15).sum() > 8 else 0.5
    return np.clip(ink / max(peak, 0.25), 0, 1)


def remove_rules(ink: np.ndarray) -> np.ndarray:
    """Erase long thin horizontal lines (the printed rule) but keep strokes that cross them."""
    import cv2

    height, width = ink.shape
    mask = (ink > 0.3).astype(np.uint8)
    # Rules are thin and go across most of the field. One pixel of wiggle handles
    # skew; a big gap ends the line so a digit wont count.
    joined = cv2.morphologyEx(cv2.dilate(mask, np.ones((3, 1), np.uint8)), cv2.MORPH_CLOSE, np.ones((1, 3), np.uint8))
    span = max(40, int(width * 0.4))
    if span > width:
        return ink
    core = cv2.morphologyEx(joined, cv2.MORPH_OPEN, np.ones((1, span), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(core, connectivity=8)
    for index in range(1, count):
        if stats[index][3] > max(7, height * 0.16):
            core[labels == index] = 0
    if not core.any():
        return ink
    lines = cv2.dilate(core, np.ones((3, span // 2 * 2 + 1), np.uint8)) & joined
    reach = max(2, round(height * 0.05))
    # Keep a rule pixel if ink carries on above and below it.
    off = ((mask == 1) & (lines == 0)).astype(np.uint8)
    above = cv2.dilate(off, np.ones((reach + 1, 1), np.uint8), anchor=(0, reach))
    below = cv2.dilate(off, np.ones((reach + 1, 1), np.uint8), anchor=(0, 0))
    cleaned = ink.copy()
    cleaned[(lines == 1) & ~((above == 1) & (below == 1))] = 0
    return cleaned


def normalize_line(gray: np.ndarray, *, rules: bool = True) -> np.ndarray | None:
    """Crop to the writing and scale it to the network's height. None means no ink."""
    import cv2

    ink = ink_map(gray)
    if rules:
        ink = remove_rules(ink)
    height, width = ink.shape
    mask = (ink > 0.35).astype(np.uint8)
    count, labels, stats, centers = cv2.connectedComponentsWithStats(mask, connectivity=8)
    keep = np.zeros(count, dtype=bool)
    least = max(3, (height * 0.022) ** 2)
    for index in range(1, count):
        x, y, w, h, area = stats[index]
        touches = y == 0 or y + h == height or x == 0 or x + w == width
        # Stuff cut off by the crop edge is usually a nearby label or line.
        if area < least or (touches and (h < height * 0.22 or w < 3)):
            continue
        keep[index] = True
    if not keep.any():
        return None
    ink = np.where(keep[labels], ink, 0)
    soft = cv2.dilate(keep[labels].astype(np.uint8), np.ones((3, 3), np.uint8))
    ink = ink * soft
    ys, xs = np.where(keep[labels])
    top, bottom, left, right = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    tall = max(bottom - top, height * 0.22)
    middle = (top + bottom) / 2
    scale = INK_HEIGHT / tall
    if (right - left) * scale > MAX_WIDTH - 16:
        scale = (MAX_WIDTH - 16) / (right - left)
    matrix = np.float32([[scale, 0, 8 - left * scale], [0, scale, HEIGHT / 2 - middle * scale]])
    out_width = min(MAX_WIDTH, max(MIN_WIDTH, int(math.ceil((right - left) * scale)) + 16))
    if scale < 1:  # anti-alias before shrinking
        ink = cv2.GaussianBlur(ink, (0, 0), 0.5 / scale)
    return cv2.warpAffine(ink, matrix, (out_width, HEIGHT), flags=cv2.INTER_LINEAR).astype(np.float32)


def log_softmax(values: np.ndarray) -> np.ndarray:
    values = values - values.max(axis=-1, keepdims=True)
    return values - np.log(np.exp(values).sum(axis=-1, keepdims=True))


def allowed_mask(field_type: str) -> np.ndarray | None:
    letters = ALLOWED.get(field_type)
    if letters is None:
        return None
    mask = np.zeros(len(CHARSET) + 1, dtype=bool)
    mask[BLANK] = True
    for letter in letters:
        mask[CHARSET.index(letter) + 1] = True
    return mask


def beam_search(logp: np.ndarray, width: int = 12) -> list[tuple[str, float]]:
    """CTC prefix beam search. Returns (text, log probability), best first."""
    beams: dict[tuple[int, ...], tuple[float, float]] = {(): (0.0, -math.inf)}
    add = np.logaddexp
    for step in logp:
        classes = [c for c in np.argsort(step)[-8:] if step[c] > -12]
        following: dict[tuple[int, ...], list[float]] = {}
        for prefix, (p_blank, p_char) in beams.items():
            for c in classes:
                c, p = int(c), float(step[c])
                if c == BLANK:
                    entry = following.setdefault(prefix, [-math.inf, -math.inf])
                    entry[0] = add(entry[0], add(p_blank, p_char) + p)
                    continue
                longer = following.setdefault((*prefix, c), [-math.inf, -math.inf])
                if prefix and prefix[-1] == c:
                    longer[1] = add(longer[1], p_blank + p)
                    entry = following.setdefault(prefix, [-math.inf, -math.inf])
                    entry[1] = add(entry[1], p_char + p)
                else:
                    longer[1] = add(longer[1], add(p_blank, p_char) + p)
        ranked = sorted(following.items(), key=lambda item: -add(*item[1]))[:width]
        beams = {prefix: (scores[0], scores[1]) for prefix, scores in ranked}
    return [("".join(CHARSET[c - 1] for c in prefix), float(add(*scores))) for prefix, scores in beams.items()]


def ctc_score(logp: np.ndarray, text: str) -> float:
    """Log probability the network gives one exact string (CTC forward algorithm)."""
    try:
        labels = [CHARSET.index(c) + 1 for c in text]
    except ValueError:
        return -math.inf
    if not labels:
        return float(logp[:, BLANK].sum())
    states = [BLANK]
    for label in labels:
        states += [label, BLANK]
    size, steps = len(states), len(logp)
    if steps < len(labels):
        return -math.inf
    symbols = np.array(states)
    # A state may skip the blank before it when the label differs from two states back.
    skip = np.zeros(size, dtype=bool)
    skip[2:] = (symbols[2:] != BLANK) & (symbols[2:] != symbols[:-2])
    alpha = np.full(size, -np.inf)
    alpha[0], alpha[1] = logp[0, BLANK], logp[0, labels[0]]
    for t in range(1, steps):
        stay = alpha
        step = np.concatenate([[-np.inf], alpha[:-1]])
        jump = np.where(skip, np.concatenate([[-np.inf, -np.inf], alpha[:-2]]), -np.inf)
        alpha = np.logaddexp(np.logaddexp(stay, step), jump) + logp[t, symbols]
    return float(np.logaddexp(alpha[-1], alpha[-2]))


def well_formed(text: str, field_type: str) -> bool:
    """Whether a reading has the shape this field requires."""
    digits = re.sub(r"\D", "", text)
    if field_type == "zip":
        return bool(re.fullmatch(r"\d{5}(-?\d{4})?", text))
    if field_type == "phone":
        return len(digits) in {7, 10} or (len(digits) == 11 and digits[0] == "1")
    if field_type == "integer":
        return 1 <= len(text) <= 3
    if field_type == "date":
        match = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})(?:[-/.](\d{2}|\d{4}))?", text)
        if not match:
            return False
        # No year means 2/29 is fine.
        year = match[3] or "24"
        try:
            date(int(year) if len(year) == 4 else 2000 + int(year), int(match[1]), int(match[2]))
        except ValueError:
            return False
        return True
    return bool(text.strip())


# How much score a properly formatted answer can lose to a weirdly formatted one.
SHAPE_BONUS = {"zip": 3.0, "phone": 3.0, "date": 5.0, "integer": 1.5}


class HandwritingModel:
    """OpenCV DNN wrapper around eval/models/handwriting.onnx."""

    def __init__(self, path: Path = MODEL_DIR / "handwriting.onnx"):
        import cv2

        self._load = lambda: cv2.dnn.readNetFromONNX(str(path))
        # A network can only read one line at a time, so forms read together each borrow one.
        self._idle = [self._load()]
        self._lock = threading.Lock()

    def logits(self, line: np.ndarray) -> np.ndarray:
        # Reuse a few widths so we dont rebuild the network for every crop.
        width = next(w for w in (128, 256, 384, 512, MAX_WIDTH) if line.shape[1] <= w)
        padded = np.zeros((1, 1, HEIGHT, width), np.float32)
        padded[0, 0, :, : line.shape[1]] = line
        with self._lock:
            net = self._idle.pop() if self._idle else None
        net = net or self._load()
        net.setInput(padded)
        out = net.forward()[0, :, 0, :].T.copy()  # time x classes; the network reuses its own memory
        with self._lock:
            self._idle.append(net)
        return out

    def read(self, gray: np.ndarray, field_type: str, vision: list[str] | None = None) -> tuple[str, dict[str, float]]:
        """The best reading of a field and the signals behind it. See rank."""
        ranked, signals = self.rank(gray, field_type, vision)
        return (ranked[0][0], signals) if ranked else ("", {})

    def rank(
        self, gray: np.ndarray, field_type: str, vision: list[str] | None = None
    ) -> tuple[list[tuple[str, float]], dict[str, float]]:
        """Readings with their scores, best first, and the signals behind the best one.

        vision is Apple Vision's reading first, then its other candidates.

        Every option is scored by this network, so Vision can win only where the
        handwriting supports it, and the network can overrule Vision where it doesnt.
        """
        return self.rank_seen(self.look(gray), field_type, vision)

    def look(self, gray: np.ndarray) -> np.ndarray | None:
        """What the network sees in a field, before any reading is chosen. None means no ink."""
        line = normalize_line(gray)
        return None if line is None else self.logits(line)[: max(4, line.shape[1] // 4 + 1)]

    def rank_seen(
        self, logits: np.ndarray | None, field_type: str, vision: list[str] | None = None
    ) -> tuple[list[tuple[str, float]], dict[str, float]]:
        """rank, for a field the network already looked at."""
        if logits is None:
            return [], {}
        free = log_softmax(logits)
        mask = allowed_mask(field_type)
        if mask is not None:
            logits = np.where(mask[None], logits, -1e4)
        logp = log_softmax(logits)
        bonus = SHAPE_BONUS.get(field_type, 0.0)
        raw: dict[str, float] = {}
        score: dict[str, float] = {}
        for text, value in beam_search(logp):
            raw[text], score[text] = value, value + bonus * well_formed(text, field_type)
        for rank, option in enumerate(vision or []):
            text = vision_option(option, field_type)
            extra = VISION_BONUS[field_type in ALLOWED][min(rank, 1)]
            if not text or extra is None:
                continue
            value = max(ctc_score(logp, v) for v in ({text} if mask is not None else spellings(text)))
            total = value + bonus * well_formed(text, field_type) + extra
            if total > score.get(text, -math.inf):
                raw[text], score[text] = value, total
        if field_type not in ALLOWED and field_type != "name":  # names are often not words
            for text in score:
                score[text] += DICTIONARY_BONUS * known_words(text)
        ranked = sorted(score.items(), key=lambda item: -item[1])
        text, best = ranked[0]
        second = ranked[1][1] if len(ranked) > 1 else best - 20
        # How much probability the unrestricted model gives allowed characters.
        fit = float(np.exp(free[:, mask]).sum(axis=1).min()) if mask is not None else 1.0
        return ranked, {"logp": raw[text], "margin": best - second, "fit": fit, "length": float(len(text))}


# Score added to Apple Vision's reading (first) and to its other candidates (second),
# for number fields (True) and words (False). Chosen on calibration pages.
VISION_BONUS = {True: (3.0, None), False: (5.0, 3.0)}
# Score for a reading made of dictionary words, scaled by the share that are.
DICTIONARY_BONUS = 4.0
DICTIONARY = Path("/usr/share/dict/words")


@lru_cache(maxsize=1)
def dictionary() -> frozenset[str]:
    """English words from the system list. Without one, no reading gets the bonus."""
    try:
        return frozenset(word.lower() for word in DICTIONARY.read_text().split())
    except OSError:
        return frozenset()


def known_words(text: str) -> float:
    words = re.findall(r"[A-Za-z]+", text)
    return sum(w.lower() in dictionary() for w in words) / len(words) if words else 0.0


def vision_option(text: str, field_type: str) -> str:
    """Vision's text cut down to what this field can hold."""
    text = " ".join((text or "").split())
    letters = ALLOWED.get(field_type)
    if letters is None:
        return "".join(c for c in text if c in CHARSET)
    if " " not in letters:
        text = text.replace(" ", "")
    return "".join(c for c in text if c in letters).strip()


def spellings(text: str) -> set[str]:
    """Handwriting rarely shows case clearly, so score the likeliest casings."""
    return {text, text.lower(), text.upper(), text.title(), text.capitalize()}


@lru_cache(maxsize=1)
def load_model() -> HandwritingModel | None:
    path = MODEL_DIR / "handwriting.onnx"
    if not path.is_file():
        return None
    try:
        return HandwritingModel(path)
    except Exception:
        logger.exception("The handwriting model could not be loaded; digits will use other engines")
        return None


@lru_cache(maxsize=1)
def load_confidence() -> dict | None:
    path = MODEL_DIR / "confidence.json"
    return json.loads(path.read_text()) if path.is_file() else None


MAX_OPTIONS = 3
OPTION_GAP = 12.0  # a reading scoring this far below the best is not worth offering


def same_answer(text: str, field_type: str) -> str:
    """Readings with the same key would be the same answer to a person."""
    if field_type == "date":
        return re.sub(r"[-/.]+", "/", text)
    if field_type in ALLOWED:
        return re.sub(r"\D", "", text)
    return "".join(text.split()).lower()


def other_readings(ranked: list[tuple[str, float]], chosen: str, field_type: str) -> list[str]:
    """Up to three plausible readings besides the chosen one, best first."""
    seen = {same_answer(chosen, field_type), ""}
    options: list[str] = []
    for text, score in ranked:
        key = same_answer(text, field_type)
        if key in seen or score < ranked[0][1] - OPTION_GAP:
            continue
        seen.add(key)
        options.append(text.strip())
        if len(options) == MAX_OPTIONS:
            break
    return options


def compact(text: str) -> str:
    return re.sub(r"[^0-9a-z]", "", (text or "").lower())
