# Architecture

```mermaid
flowchart LR
    U[Upload<br/>PDF, photo, scan] --> I[imaging.py<br/>decode, strip metadata, cap size]
    I --> A[alignment.py<br/>match printed layout]
    A --> F{Field type}
    F -->|number| H[handwriting.py<br/>CNN + CTC beam search]
    F -->|word| V[Apple Vision<br/>or the CNN on Linux]
    F -->|box| B[Ink inside a visible outline]
    H --> C[confidence.py<br/>calibrated probability]
    V -.agreement.-> C
    C -->|high| Q[Quick check]
    C -->|low| O[One at a time]
    V --> O
    B --> Q
    Q --> D[(SQLite, encrypted values)]
    O --> D
    D --> E[CSV / XLSX]
```

| Path | What it does |
| --- | --- |
| `backend/app.py` | FastAPI routes, storage, review decisions, resume after a crash |
| `backend/security.py` | Host, origin, and token checks, response headers, upload size limit |
| `backend/imaging.py` | Turns uploads into clean page images |
| `backend/extraction.py` | Chooses a reader for each field and sets its tier |
| `backend/forms.py` | Reads a blank form and packs layouts into shareable files |
| `backend/exporting.py` | Spreadsheets that keep leading zeros and cannot run formulas |
| `eval/handwriting.py` | Line normalization, CTC decoding, field shapes |
| `eval/confidence.py` | Probability that a reading is right |
| `eval/alignment.py` | Layout registration and wrong-form rejection |
| `eval/layouts.py` | Built-in and added layouts, validated and stored as JSON |
| `eval/detect.py` | Suggests answer boxes on a blank form |
| `eval/models/` | ONNX weights (25 MB), the fitted confidence model, and blank pages for the built-in layouts |
| `research/handwriting/` | Data extraction, training, calibration, benchmarks |
| `frontend/` | Static Next.js pages served by FastAPI. Review runs in `public/app.js`. |

## Decisions

### Number and word recognition

Tally uses a 6.4-million-parameter convolutional CTC model. It runs the ONNX file in OpenCV. On the same 2,000 NIST crops, it read 91.3% of numbers correctly, Apple Vision 69.8%, and Tesseract 11.3%.

On macOS the two engines check each other. Apple Vision returns its best reading and a few alternatives, with and without language correction. The CTC model scores every one of them, along with its own beam-search readings, by how well it explains the ink. Vision's readings get a fixed head start, and outside name fields, readings made of dictionary words get a small one too. All three bonuses were chosen on calibration pages. On those pages this raised word fields from 58% to 73% exact. Without Vision, the CTC model reads everything alone.

Beam search gives well-formed values a small scoring preference. That lets a plausible date beat a close alternative while keeping enough room to flag an unreadable date or ZIP for review.

### Review

The confidence model fits its scores on held-out NIST writers and held-out printed prompt slots (`hsf_4`, prompts 50 to 74). In the whole-form benchmark, 12 of 4,079 values shown in quick check were wrong. The quick check shows each value beside its handwriting and enables confirmation once every crop has loaded. The server verifies that every field submitted for group confirmation qualifies for it.

Checkbox detection requires a visible printed outline so a blank area on a misaligned page goes to individual review. Every checkbox shown in quick check was correct in the benchmark.

### Added layouts

A layout is a blank page plus a box and a type for each answer. Scans are aligned to the blank by its printed words, which decide whether it is the right form, and by rule corners, which stop a page with all its words at the top from stretching. Tally then inpaints the blank's own ink out of each field before reading it, and reads a checkbox by how much darker it is than on the blank.

Built-in layouts are read the same way, against blank pages shipped in `eval/models/blanks/` (`tools/make_reader_blanks.py` draws them). Each field is read with a few pixels of margin below its box, because people write down onto the rule. Added layouts review one field at a time until someone turns on the quick check, because its scores were not calibrated on their form. [docs/LAYOUTS.md](LAYOUTS.md) covers setup.

### Storage

One FastAPI process and a SQLite file support one reviewer on one computer. OCR runs outside write transactions, and image decoding runs off the event loop. A reviewer can save while another batch is being read.

## Failure behavior

A killed process resumes extraction from the first unread form. A page that will not align gets no suggestions and is shown whole. A layout file with a mistake hides that layout only. If the model file cannot be loaded, the error is logged and other engines are used. If the encryption key is unavailable, retained uploads are refused. A second tab cannot overwrite a decision.

## Known limits

Layouts are one page each. Upright scans align directly; sideways (90°/270°) and upside-down (180°) scans retry rotated orientations during alignment. One user. Source images are ordinary files until review ends, and the encryption key sits beside the database, so use an encrypted disk. Sign-in sheets export one line per person when `people=true`; the API default is still one row per form.
