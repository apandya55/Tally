"""Train the CTC handwriting recognizer on NIST SD19.

Splits are by writer, and calibration/test use held-out printed prompt slots:
    train        hsf_0 to hsf_3, hsf_6, hsf_8 (about 2,670 writers, prompts 00-49)
    calibration  hsf_4 forms with prompts 50-74 (model choice, confidence model)
    test         hsf_4 forms with prompts 75-99 (never read here)

hsf_7 has new writers but the same prompts as training, so a model that memorized
prompts would look good on it. It is only ever reported as a secondary number.

    python research/handwriting/train.py --fields ~/.cache/tally-data/fields \
        --chars ~/.cache/tally-data/sd19_field/by_field --out eval/models

--names adds real first names and surnames cut from paper forms (names.py). It runs on
an NVIDIA GPU, an Apple GPU, or the processor, whichever it finds first.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import torch
from torch import nn
from torch.utils.data import DataLoader, Dataset, IterableDataset

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).parent))
from compose import Compose  # noqa: E402
from names import Names, rescan, same  # noqa: E402

from eval.handwriting import CHARSET, HEIGHT, MAX_WIDTH, allowed_mask, normalize_line  # noqa: E402

TRAIN = ("hsf_0", "hsf_1", "hsf_2", "hsf_3", "hsf_6", "hsf_8")
CODE = {c: i + 1 for i, c in enumerate(CHARSET)}


class Block(nn.Module):
    """Residual temporal convolution: long context without recurrence."""

    def __init__(self, channels: int, dilation: int, drop: float):
        super().__init__()
        self.body = nn.Sequential(
            nn.Conv2d(channels, channels, (1, 5), padding=(0, 2 * dilation), dilation=(1, dilation), groups=channels, bias=False),
            nn.BatchNorm2d(channels), nn.ReLU(),
            nn.Conv2d(channels, channels * 2, 1, bias=False), nn.BatchNorm2d(channels * 2), nn.ReLU(), nn.Dropout(drop),
            nn.Conv2d(channels * 2, channels, 1, bias=False), nn.BatchNorm2d(channels),
        )

    def forward(self, x):
        return torch.relu(x + self.body(x))


class Recognizer(nn.Module):
    """wide scales every channel count; blocks is how many dilated context blocks follow the stem.

    The defaults are the published 2M-parameter model. Every layer stays importable by OpenCV.
    """

    def __init__(self, classes: int, drop: float = 0.15, wide: float = 1.0, blocks: int = 3):
        super().__init__()

        def conv(a, b, k=3, s=1):
            return [nn.Conv2d(a, b, k, stride=s, padding=k // 2, bias=False), nn.BatchNorm2d(b), nn.ReLU()]

        c = [round(v * wide) for v in (24, 32, 64, 128, 192, 256)]
        self.stem = nn.Sequential(
            *conv(1, c[0]), *conv(c[0], c[1]), nn.MaxPool2d(2, 2),            # 20 x W/2
            *conv(c[1], c[2]), *conv(c[2], c[2]), nn.MaxPool2d(2, 2),         # 10 x W/4
            *conv(c[2], c[3]), *conv(c[3], c[3]), nn.MaxPool2d((2, 1), (2, 1)),  # 5 x W/4
            *conv(c[3], c[4]), nn.Dropout(drop),
            nn.Conv2d(c[4], c[5], (5, 3), padding=(0, 1), bias=False), nn.BatchNorm2d(c[5]), nn.ReLU(),  # 1 x W/4
        )
        self.context = nn.Sequential(*(Block(c[5], (1, 2, 4, 8)[i % 4] if blocks > 3 else 2**i, drop) for i in range(blocks)))
        self.head = nn.Conv2d(c[5], classes, 1)

    def forward(self, x):
        y = self.head(self.context(self.stem(x)))
        return y.squeeze(2).transpose(1, 2)  # batch, time, classes


def sample_text(r: random.Random, words: list[str], names: list[str]) -> str:
    kind = r.random()
    d = lambda n: "".join(str(r.randint(0, 9)) for _ in range(n))  # noqa: E731
    if kind < 0.14:  # phone
        return r.choice([f"{d(3)}-{d(4)}", f"{d(3)}-{d(3)}-{d(4)}", f"({d(3)}) {d(3)}-{d(4)}", f"{d(3)} {d(3)} {d(4)}", f"{d(3)}.{d(3)}.{d(4)}", d(10)])
    if kind < 0.30:  # date
        s = r.choice("//-.")
        m, day = r.randint(1, 12), r.randint(1, 31)
        year = r.choice([f"{s}{r.randint(0, 99):02d}", f"{s}{r.randint(1930, 2030)}", ""])
        return f"{m:02d}{s}{day:02d}{year}" if r.random() < 0.4 else f"{m}{s}{day}{year}"
    if kind < 0.38:  # zip and counts
        return r.choice([d(5), d(1), d(2), f"{d(5)}-{d(4)}"])
    if kind < 0.46:
        return f"{r.randint(1, 9999)} {r.choice(words).capitalize()} {r.choice(['St', 'Ave', 'Rd', 'Blvd', 'Ln', 'Dr', 'Way', 'Pl', 'Ct', 'St.', 'Ave.'])}" + (f" #{r.randint(1, 40)}" if r.random() < 0.1 else "")
    if kind < 0.70:  # names, real and pronounceable inventions, so the model cannot lean on a lexicon
        def name():
            if r.random() < 0.5:
                return r.choice(names)
            return "".join(r.choice("bcdfghjklmnpqrstvwxyz") + r.choice("aeiouy") + (r.choice("lnrst") if r.random() < 0.4 else "") for _ in range(r.randint(1, 3))).capitalize()
        text = " ".join(name() for _ in range(r.choice([1, 1, 2, 2, 3])))
    elif kind < 0.74:
        text = r.choice(["Y", "N", "Yes", "No", "X", "None", "N/A"])
    else:
        text = " ".join(r.choice(words) for _ in range(r.randint(1, 4)))
        text = r.choice([text, text.capitalize(), text.title()])
    if r.random() < 0.2:
        text = text.upper()
    if r.random() < 0.06 and " " in text:
        text = text.replace(" ", r.choice([", ", " & ", "-", "'s "]), 1)
    return text


def degrade(strip: np.ndarray, r: random.Random) -> np.ndarray:
    """Turn a 300 DPI binary strip into what a scan or phone photo of a Tally field looks like."""
    g = 255 - strip
    if r.random() < 0.5:
        k = np.ones((2, 2), np.uint8)
        g = cv2.dilate(g, k) if r.random() < 0.6 else cv2.erode(g, k)
    h, w = g.shape
    top, bottom, side = r.randint(4, 34), r.randint(2, 34), r.randint(4, 40)
    g = cv2.copyMakeBorder(g, top, bottom, side, r.randint(4, 120), cv2.BORDER_CONSTANT, value=0)
    h, w = g.shape
    angle, shear = r.uniform(-2.5, 2.5), r.uniform(-0.28, 0.28)
    sx, sy = r.uniform(0.82, 1.18), r.uniform(0.88, 1.12)
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    m = np.vstack([m, [0, 0, 1]]) @ np.array([[sx, shear, -shear * h / 2], [0, sy, 0], [0, 0, 1]])
    g = cv2.warpAffine(g, m[:2].astype(np.float32), (round(w * max(1.0, sx)) + 10, h), flags=cv2.INTER_LINEAR)
    h, w = g.shape
    if r.random() < 0.65:  # the printed rule under the writing
        y = h - r.randint(2, max(3, bottom + 8))
        cv2.line(g, (0, y), (w, y + r.randint(-3, 3)), r.randint(70, 255), r.randint(1, 5))
    if r.random() < 0.15:  # tail of the printed label above
        cv2.putText(g, "".join(r.choice("abcdenorst") for _ in range(r.randint(4, 14))), (r.randint(0, 40), r.randint(-4, 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.9, 160, 2)
    ink = r.uniform(0.45, 1.0)
    paper = r.uniform(170, 255)
    shade = np.linspace(1.0, r.uniform(0.75, 1.0), w, dtype=np.float32)[None]
    page = paper * shade * (1 - ink * (g.astype(np.float32) / 255))
    if r.random() < 0.2:  # a fold or crease crossing the field
        for _ in range(r.randint(1, 2)):
            x0, x1 = r.uniform(-0.3, 1.3) * w, r.uniform(-0.3, 1.3) * w
            cv2.line(page, (round(x0), 0), (round(x1), h), float(paper * r.uniform(0.55, 0.9)), r.randint(1, 4))
    if r.random() < 0.12:  # a stain or shadow
        mask = np.zeros_like(page)
        cv2.circle(mask, (r.randint(0, w), r.randint(0, h)), r.randint(h // 4, h), 1.0, -1)
        page = page * (1 - cv2.GaussianBlur(mask, (0, 0), h / 6) * r.uniform(0.1, 0.35))
    factor = r.choice([1.0, 1.0, 1.5, 2.0, 2.0, 2.6, 3.0, 3.0])
    if factor > 1:
        page = cv2.resize(page, (max(16, round(w / factor)), max(16, round(h / factor))), interpolation=cv2.INTER_AREA)
    if r.random() < 0.6:
        # Some cheap scanners blur by two or more pixels even at 100 DPI.
        sigma = r.uniform(1.0, 2.5) if factor >= 2.6 and r.random() < 0.45 else r.uniform(0.3, 1.1)
        page = cv2.GaussianBlur(page, (0, 0), sigma)
    if r.random() < 0.35:  # washed-out contrast
        page = page * r.uniform(0.65, 0.9) + r.uniform(10, 40)
    page = page + np.random.default_rng(r.getrandbits(32)).normal(0, r.uniform(0, 7), page.shape)
    if r.random() < 0.4:
        ok, data = cv2.imencode(".jpg", np.clip(page, 0, 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, r.randint(30, 90)])
        page = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    return np.clip(page, 0, 255).astype(np.uint8)


# (padded width, batch size). A few fixed shapes keep GPU memory flat.
BUCKETS = ((128, 96), (224, 64), (384, 32), (544, 24))
# Share of training lines that are real names, when they are supplied.
REAL_NAMES = 0.3


class NameLines(Dataset):
    """Real names, unmodified, for validation."""

    def __init__(self, names: Names, count: int):
        self.names, self.picked = names, random.Random(2).sample(range(len(names)), min(count, len(names)))

    def __len__(self):
        return len(self.picked)

    def __getitem__(self, index):
        strip, text = self.names[self.picked[index]]
        line = normalize_line(strip)
        return (np.zeros((HEIGHT, 64), np.float32) if line is None else line[:, :MAX_WIDTH]), text


class Fields(Dataset):
    """Whole NIST fields, unmodified, for validation."""

    def __init__(self, records, root: Path):
        self.records, self.root = records, root

    def __len__(self):
        return len(self.records)

    def __getitem__(self, index):
        record = self.records[index]
        line = normalize_line(cv2.imread(str(self.root / record["file"]), cv2.IMREAD_GRAYSCALE))
        return (np.zeros((HEIGHT, 64), np.float32) if line is None else line[:, :MAX_WIDTH]), record["truth"]


def separate_digits(strip: np.ndarray, count: int) -> list[np.ndarray] | None:
    """Split a strip into its digits when blank columns already separate them."""
    ink = strip < 128
    ink[:6], ink[-6:] = False, False  # box edges
    columns = ink.any(axis=0)
    edges = np.flatnonzero(np.diff(np.concatenate([[0], columns.view(np.uint8), [0]])))
    runs = [(a, b) for a, b in edges.reshape(-1, 2) if ink[:, a:b].sum() > 25]
    return [strip[:, a:b] for a, b in runs] if len(runs) == count else None


class TrainingBatches(IterableDataset):
    """Endless augmented batches, grouped by width inside each worker."""

    def __init__(self, records, root: Path, composer: Compose, lists: Path, names: Names | None = None):
        self.lists, self.names = lists, names
        self.records = [(r["file"], r["truth"]) for r in records]
        self.by_writer: dict[str, list[tuple[str, str]]] = {}
        for r in records:
            self.by_writer.setdefault(r["writer"], []).append((r["file"], r["truth"]))
        self.people = sorted(self.by_writer)
        self.root, self.composer = root, composer

    def resequence(self, r: random.Random) -> tuple[np.ndarray, str] | None:
        """One writer's real digits in a new order, so prompts cannot be memorized."""
        pool = []
        for file, truth in r.sample(self.by_writer[r.choice(self.people)], 4):
            parts = separate_digits(cv2.imread(str(self.root / file), cv2.IMREAD_GRAYSCALE), len(truth))
            if parts:
                pool += zip(parts, truth, strict=True)
        if len(pool) < 3:
            return None
        picked = [r.choice(pool) for _ in range(r.choice([1, 2, 2, 3, 4, 5, 5, 5, 6, 7, 10]))]
        height = max(part.shape[0] for part, _ in picked)
        gap = r.randint(0, 14)
        row = []
        for part, _ in picked:
            space = np.full((height, max(1, gap + r.randint(-4, 5))), 255, np.uint8)
            cell = np.full((height, part.shape[1]), 255, np.uint8)
            shift = r.randint(-2, 2)
            cell[max(0, shift) : max(0, shift) + part.shape[0] - abs(shift)] = part[max(0, -shift) : part.shape[0] - max(0, shift)][: height - max(0, shift)]
            row += [space, cell]
        return np.hstack([*row, np.full((height, 8), 255, np.uint8)]), "".join(c for _, c in picked)

    def __iter__(self):
        cv2.setNumThreads(1)
        words = [w for w in (self.lists / "words").read_text().split() if 2 <= len(w) <= 11]
        names = (self.lists / "propernames").read_text().split()
        r = random.Random(torch.initial_seed())
        waiting: list[list] = [[] for _ in BUCKETS]
        while True:
            if self.names and r.random() < REAL_NAMES:
                strip, text = self.names.draw(r)
                self.queue(waiting, normalize_line(rescan(strip, r)), text)
                yield from self.full(waiting)
                continue
            kind = r.random()
            if kind < 0.3:
                made = self.resequence(r)
                if made is None:
                    continue
                strip, text = made
            elif kind < 0.5:
                file, text = r.choice(self.records)
                strip = cv2.imread(str(self.root / file), cv2.IMREAD_GRAYSCALE)
            else:
                text = sample_text(r, words, names)
                if any(c not in CODE for c in text):
                    continue
                strip = self.composer.draw(text, r)
            self.queue(waiting, normalize_line(degrade(strip, r)), text)
            yield from self.full(waiting)

    @staticmethod
    def queue(waiting: list[list], line: np.ndarray | None, text: str) -> None:
        # CTC needs at least one step per character plus repeats.
        if line is None or line.shape[1] // 4 <= len(text) * 1.5 + 1:
            return
        slot = next((i for i, (w, _) in enumerate(BUCKETS) if line.shape[1] <= w), None)
        if slot is not None:
            waiting[slot].append((line, text))

    @staticmethod
    def full(waiting: list[list]):
        for slot, (width, size) in enumerate(BUCKETS):
            if len(waiting[slot]) == size:
                yield collate(waiting[slot], width)
                waiting[slot] = []


def collate(batch, width: int | None = None):
    widths = [line.shape[1] for line, _ in batch]
    width = width or min(MAX_WIDTH, (max(widths) + 127) // 128 * 128)
    images = np.zeros((len(batch), 1, HEIGHT, width), np.float32)
    for i, (line, _) in enumerate(batch):
        images[i, 0, :, : min(width, line.shape[1])] = line[:, :width]
    targets = [CODE[c] for _, text in batch for c in text]
    return (torch.from_numpy(images), torch.tensor(targets, dtype=torch.long),
            torch.tensor([max(4, w // 4) for w in widths]), torch.tensor([len(t) for _, t in batch]), [t for _, t in batch])


def greedy(logits: np.ndarray, mask=None) -> str:
    if mask is not None:
        logits = np.where(mask, logits, -1e9)
    best, out, last = logits.argmax(-1), [], 0
    for c in best:
        if c and c != last:
            out.append(CHARSET[c - 1])
        last = c
    return "".join(out)


def evaluate(model, loader, device, kind: str = "integer"):
    model.eval()
    mask = allowed_mask(kind)
    right = total = 0
    with torch.no_grad():
        for images, _, lengths, _, texts in loader:
            logits = model(images.to(device)).float().cpu().numpy()
            for row, n, text in zip(logits, lengths, texts, strict=True):
                right += same(greedy(row[: n + 1], mask), text)
                total += 1
    return right / total


class Exported(nn.Module):
    """Only layers the app's pinned OpenCV can import; the app drops the unit height."""

    def __init__(self, model: Recognizer):
        super().__init__()
        self.net = nn.Sequential(model.stem, model.context, model.head)
        self.eval()  # export restores this mode, so it must not be training mode

    def forward(self, x):
        return self.net(x)  # 1 x classes x 1 x time


def export(model: Recognizer, path: Path) -> None:
    torch.onnx.export(Exported(model.cpu().eval()), torch.zeros(1, 1, HEIGHT, 256), str(path), input_names=["image"],
                      output_names=["logits"], dynamic_axes={"image": {3: "width"}, "logits": {3: "time"}}, opset_version=13, dynamo=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fields", type=Path, required=True)
    parser.add_argument("--chars", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=ROOT / "eval" / "models")
    parser.add_argument("--epochs", type=int, default=16)
    parser.add_argument("--steps", type=int, default=700, help="batches per epoch")
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--lr", type=float, default=2e-3)
    parser.add_argument("--resume", type=Path)
    parser.add_argument("--wide", type=float, default=1.0, help="channel multiplier (1.0 is the published model)")
    parser.add_argument("--blocks", type=int, default=3, help="dilated context blocks")
    parser.add_argument("--save", type=Path, help="checkpoint folder (default: --fields)")
    parser.add_argument("--names", type=Path, help="folder names.py packed, to train on real names too")
    parser.add_argument("--lists", type=Path, default=Path("/usr/share/dict"), help="folder with the words and propernames lists")
    args = parser.parse_args()
    torch.manual_seed(0)
    save = args.save or args.fields
    save.mkdir(parents=True, exist_ok=True)
    records = [json.loads(line) for line in (args.fields / "fields.jsonl").read_text().splitlines()]
    train = [r for r in records if r["partition"] in TRAIN]
    calibration = [r for r in records if r["partition"] == "hsf_4" and int(r["writer"][-2:]) < 75 and r["row"]]
    r = random.Random(1)
    check = r.sample(calibration, min(3000, len(calibration)))
    print(f"train {len(train)} fields from {len({x['writer'] for x in train})} writers; calibration {len(calibration)}", flush=True)
    composer = Compose(args.chars, args.fields / "glyphs_train.npy")
    print("glyphs", sum(len(v) for v in composer.index.values()), flush=True)
    names = Names(args.names, "train") if args.names else None
    batches = TrainingBatches(train, args.fields / "img", composer, args.lists, names)
    loader = iter(DataLoader(batches, batch_size=None, num_workers=args.workers))
    valid = DataLoader(Fields(check, args.fields / "img"), batch_size=64, collate_fn=collate)
    people = DataLoader(NameLines(Names(args.names, "validation"), 3000), batch_size=64, collate_fn=collate) if args.names else None
    device = "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"
    model = Recognizer(len(CHARSET) + 1, wide=args.wide, blocks=args.blocks).to(device)
    if args.resume:
        model.load_state_dict(torch.load(args.resume, map_location=device, weights_only=True))
    print("parameters", sum(p.numel() for p in model.parameters()), device, flush=True)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=0.01)
    schedule = torch.optim.lr_scheduler.OneCycleLR(optimizer, args.lr, total_steps=args.epochs * args.steps + 10, pct_start=0.1)
    loss_fn = nn.CTCLoss(zero_infinity=True)
    if args.resume:
        print(f"before training: numbers {evaluate(model, valid, device):.4f}"
              + (f" names {evaluate(model, people, device, 'name'):.4f}" if people else ""), flush=True)
    best = 0.0
    args.out.mkdir(parents=True, exist_ok=True)
    for epoch in range(args.epochs):
        model.train()
        started, running = time.time(), 0.0
        for step in range(args.steps):
            images, targets, lengths, sizes, _ = next(loader)
            logp = model(images.to(device)).log_softmax(-1).transpose(0, 1)
            # CTC loss is not implemented on MPS; the rest of the step stays there.
            scored = logp.float() if device == "cuda" else logp.float().cpu()
            loss = loss_fn(scored, targets.to(scored.device), lengths.clamp(max=logp.shape[0]), sizes)
            optimizer.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 5.0)
            optimizer.step()
            schedule.step()
            running += loss.item()
            if step % 100 == 0:
                print(f"  step {step} loss {loss.item():.3f} {time.time() - started:.0f}s", flush=True)
        numbers = evaluate(model, valid, device)
        real = evaluate(model, people, device, "name") if people else None
        # Numbers and names count the same, so neither can be traded away for the other.
        accuracy = numbers if real is None else (numbers + real) / 2
        if device == "mps":
            torch.mps.empty_cache()
        print(f"epoch {epoch} loss {running / (step + 1):.4f} calibration exact {numbers:.4f}"
              + (f" names {real:.4f}" if people else "") + f" {time.time() - started:.0f}s", flush=True)
        torch.save(model.state_dict(), save / "last.pt")
        if accuracy >= best:
            best = accuracy
            torch.save(model.state_dict(), save / "best.pt")
    model.load_state_dict(torch.load(save / "best.pt", map_location="cpu"))
    model.cpu().eval()
    export(model, args.out / "handwriting.onnx")
    print("best calibration", best, "exported", args.out / "handwriting.onnx")


if __name__ == "__main__":
    main()
