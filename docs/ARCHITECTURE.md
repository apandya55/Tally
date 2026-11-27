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
| `eval/models/` | ONNX weights (8 MB) and the fitted confidence model |
| `research/handwriting/` | Data extraction, training, calibration, benchmarks |
| `frontend/` | Static Next.js pages served by FastAPI. Review runs in `public/app.js`. |

## Decisions

### Number and word recognition

Tally uses a 2-million-parameter convolutional CTC model for short number fields. It runs the ONNX file in OpenCV. On the same 2,000 NIST crops, Apple Vision read 69.8% of numbers correctly and Tesseract read 11.3%. Apple Vision reads names and free text on macOS, where it had a lower character error rate on handwritten paragraphs.

Beam search gives well-formed values a small scoring preference. That lets a plausible date beat a close alternative while keeping enough room to flag an unreadable date or ZIP for review.

### Review

The confidence model fits its scores on held-out NIST writers and held-out printed prompt slots (`hsf_4`, prompts 50 to 74). In the whole-form benchmark, 27 of 3,902 values shown in quick check were wrong. The quick check shows each value beside its handwriting and enables confirmation once every crop has loaded. The server verifies that every field submitted for group confirmation qualifies for it.

Checkbox detection requires a visible printed outline so a blank area on a misaligned page goes to individual review. Every checkbox shown in quick check was correct in the benchmark.

### Added layouts

A layout is a blank page plus a box and a type for each answer. Scans are aligned to the blank by its printed words, which decide whether it is the right form, and by rule corners, which stop a page with all its words at the top from stretching. Tally then inpaints the blank's own ink out of each field before reading it, and reads a checkbox by how much darker it is than on the blank.

Built-in layouts keep their original path, so the published results still describe it. Added layouts review one field at a time until someone turns on the quick check, because its scores were not calibrated on their form. [docs/LAYOUTS.md](LAYOUTS.md) covers setup.

### Storage

One FastAPI process and a SQLite file support one reviewer on one computer. OCR runs outside write transactions, and image decoding runs off the event loop. A reviewer can save while another batch is being read.

## Failure behavior

A killed process resumes extraction from the first unread form. A page that will not align gets no suggestions and is shown whole. A layout file with a mistake hides that layout only. If the model file cannot be loaded, the error is logged and other engines are used. If the encryption key is unavailable, retained uploads are refused. A second tab cannot overwrite a decision.

## Known limits

Layouts are one page each, and scans must be upright. One user. Source images are ordinary files until review ends, and the encryption key sits beside the database, so use an encrypted disk. Four sign-in attendees export as columns of one row.
