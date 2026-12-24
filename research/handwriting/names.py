"""Real first names and surnames cut from paper forms, for training and for one held-out test.

Source: "Handwriting Recognition" on Kaggle, more than 400,000 names from charity
forms, released as CC0. Download the archive, then pack it into one file:
    https://www.kaggle.com/datasets/landlord/handwriting-recognition

    python research/handwriting/names.py pack --archive archive.zip --out ~/.cache/tally-data/names
    python research/handwriting/names.py read --names ~/.cache/tally-data/names --split validation

Model choices use the validation split. The test split is read once, at the end.
Nearly every name is in capitals and the forms are French, so this says little
about lowercase or cursive writing.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import random
import sys
import zipfile
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from eval.handwriting import CHARSET  # noqa: E402

SPLITS = ("train", "validation", "test")
NOT_NAMES = {"", "EMPTY", "UNREADABLE", "NAN"}


def usable(text: str) -> bool:
    """Skip boxes nobody could read, and names with characters the recognizer cannot write."""
    return text.upper() not in NOT_NAMES and all(c in CHARSET for c in text)


def pack(archive: Path, out: Path) -> None:
    """Copy the images, still compressed, into one file that every loader process can map."""
    out.mkdir(parents=True, exist_ok=True)
    index: dict[str, list] = {}
    with zipfile.ZipFile(archive) as source, (out / "names.bin").open("wb") as target:
        stored = {Path(name).name: name for name in source.namelist() if name.lower().endswith(".jpg")}
        for split in SPLITS:
            table = next(name for name in source.namelist() if Path(name).name == f"written_name_{split}_v2.csv")
            index[split] = []
            for row in csv.DictReader(io.StringIO(source.read(table).decode("utf-8"))):
                text = " ".join((row["IDENTITY"] or "").split())
                if not usable(text) or row["FILENAME"] not in stored:
                    continue
                data = source.read(stored[row["FILENAME"]])
                index[split].append((target.tell(), len(data), text))
                target.write(data)
            print(split, len(index[split]), "names", flush=True)
    (out / "names.json").write_text(json.dumps(index))


class Names:
    """One split of the packed names."""

    def __init__(self, folder: Path, split: str):
        self.path = folder / "names.bin"
        self.rows = [tuple(row) for row in json.loads((folder / "names.json").read_text())[split]]
        self.data = None

    def __getstate__(self):  # each loader process maps the file itself
        return {**self.__dict__, "data": None}

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, i: int) -> tuple[np.ndarray, str]:
        if self.data is None:
            self.data = np.memmap(self.path, dtype=np.uint8, mode="r")
        start, size, text = self.rows[i]
        return cv2.imdecode(np.asarray(self.data[start : start + size]), cv2.IMREAD_GRAYSCALE), text

    def draw(self, r: random.Random) -> tuple[np.ndarray, str]:
        return self[r.randrange(len(self.rows))]


def rescan(strip: np.ndarray, r: random.Random) -> np.ndarray:
    """Vary a strip a little. These were scanned from real paper, so they need less than drawn ones."""
    page = strip.astype(np.float32)
    h, w = page.shape
    if r.random() < 0.7:
        turn = cv2.getRotationMatrix2D((w / 2, h / 2), r.uniform(-2, 2), 1.0)
        lean, wide, tall = r.uniform(-0.2, 0.2), r.uniform(0.85, 1.15), r.uniform(0.9, 1.1)
        shape = np.array([[wide, lean, -lean * h / 2], [0, tall, h * (1 - tall) / 2], [0, 0, 1]])
        matrix = (np.vstack([turn, [0, 0, 1]]) @ shape)[:2].astype(np.float32)
        page = cv2.warpAffine(page, matrix, (round(w * max(1.0, wide)) + 6, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    if r.random() < 0.3:
        factor = r.uniform(1.0, 1.7)
        page = cv2.resize(page, (max(16, round(page.shape[1] / factor)), max(16, round(h / factor))), interpolation=cv2.INTER_AREA)
    if r.random() < 0.4:
        page = cv2.GaussianBlur(page, (0, 0), r.uniform(0.3, 1.0))
    if r.random() < 0.4:  # fainter ink or greyer paper
        page = page * r.uniform(0.65, 1.0) + r.uniform(0, 40)
    noise = np.random.default_rng(r.getrandbits(32)).normal(0, r.uniform(0, 5), page.shape)
    return np.clip(page + noise, 0, 255).astype(np.uint8)


def same(a: str, b: str) -> bool:
    """Whether two readings are the same name. Capitals carry no information here."""
    return " ".join(a.upper().split()) == " ".join(b.upper().split())


def read(folder: Path, split: str, count: int, seed: int, models: list[Path]) -> dict:
    """Read the same names with Apple Vision alone and with each model, with and without Vision."""
    from PIL import Image

    from eval.handwriting import HandwritingModel
    from eval.pipeline import AppleVisionEngine

    names, vision = Names(folder, split), AppleVisionEngine()
    picked = random.Random(seed).sample(range(len(names)), min(count, len(names)))
    readers = {path.parent.name + "/" + path.name: HandwritingModel(path) for path in models}
    right: dict[str, list[bool]] = {}
    for i in picked:
        strip, text = names[i]
        seen = None
        if vision.available:
            answer = vision.predict(Image.fromarray(strip), "name", candidates=True)
            seen = [answer.text, *answer.candidates] if answer.text.strip() else None
            right.setdefault("apple_vision", []).append(same(answer.text, text))
        for name, model in readers.items():
            right.setdefault(name + " alone", []).append(same(model.read(strip, "name")[0], text))
            if vision.available:
                right.setdefault(name + " with vision", []).append(same(model.read(strip, "name", seen)[0], text))
    return {"split": split, "names": len(picked), "exact": {name: round(float(np.mean(hits)), 4) for name, hits in right.items()}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    packing = commands.add_parser("pack")
    packing.add_argument("--archive", type=Path, required=True)
    packing.add_argument("--out", type=Path, required=True)
    reading = commands.add_parser("read")
    reading.add_argument("--names", type=Path, required=True)
    reading.add_argument("--split", choices=SPLITS, default="validation")
    reading.add_argument("--count", type=int, default=1000)
    reading.add_argument("--seed", type=int, default=5)
    reading.add_argument("--model", type=Path, action="append", help="repeat to compare models (default: the app's)")
    reading.add_argument("--json", type=Path)
    args = parser.parse_args()
    if args.command == "pack":
        pack(args.archive, args.out)
        return
    result = read(args.names, args.split, args.count, args.seed, args.model or [ROOT / "eval" / "models" / "handwriting.onnx"])
    print(json.dumps(result, indent=1))
    if args.json:
        args.json.write_text(json.dumps(result, indent=1) + "\n")


if __name__ == "__main__":
    main()
