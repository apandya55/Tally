# Architecture

```mermaid
flowchart LR
    U[Upload<br/>PDF, photo, scan] --> I[imaging.py<br/>decode, strip metadata, cap size]
    I --> N[identify.py<br/>which form is it?]
    N --> A[alignment.py<br/>line up with the blank]
    A --> F{Field type}
    F -->|number| H[handwriting.py<br/>CNN + CTC beam search]
    F -->|word| V[Apple Vision<br/>or the CNN on Linux]
    F -->|box| B[Ink inside a visible outline]
    H --> C[confidence.py<br/>calibrated probability]
    V --> C
    C -->|sure| Q[Approved with the sheet]
    C -->|unsure| O[Accepted one by one]
    B --> Q
    Q --> D[(SQLite, encrypted values)]
    O --> D
    D --> E[CSV / XLSX]
```

| Path | What it does |
| --- | --- |
| `backend/app.py` | FastAPI routes |
| `backend/storage.py` | Data folder, encryption key, SQLite, memory-only batches, deleting scans |
| `backend/reading.py` | Reads several pages at once in the background, resumes after a crash |
| `backend/saving.py` | Saves a sheet's decisions, undo, and answers repeated on every sheet |
| `backend/views.py` | What the browser is told about batches and forms |
| `backend/pages.py` | Straightened page pictures for the review screen |
| `backend/security.py` | Host, origin, and token checks, response headers, upload size limit |
| `backend/imaging.py` | Turns uploads into clean page images |
| `backend/extraction.py` | Chooses a reader for each field and sets its tier |
| `backend/forms.py` | Reads a blank form and packs layouts into shareable files |
| `backend/exporting.py` | Spreadsheets that keep leading zeros and cannot run formulas |
| `eval/handwriting.py` | Line normalization, CTC decoding, field shapes |
| `eval/confidence.py` | Probability that a reading is right |
| `eval/alignment.py` | Layout registration and wrong-form rejection |
| `eval/identify.py` | Works out which layout a page is, in any rotation |
| `eval/layouts.py` | Built-in and added layouts, validated and stored as JSON |
| `eval/detect.py` | Suggests answer boxes on a blank form |
| `eval/models/` | ONNX weights (25 MB), the fitted confidence model, and blank pages for the built-in layouts |
| `research/handwriting/` | Data extraction, training, calibration, benchmarks |
| `desktop/` | Electron window that starts the service and shows the same pages. See [PLATFORMS.md](PLATFORMS.md). |
| `frontend/` | Static Next.js pages served by FastAPI. The workspace is `public/app.js`, and the review screen is `public/review.js`. |

## Decisions

### Number and word recognition

Tally uses a 6.4-million-parameter convolutional CTC model. It runs the ONNX file in OpenCV. On the same 2,000 NIST crops, it read 91.3% of numbers correctly, Apple Vision 69.8%, and Tesseract 11.3%.

On macOS the two engines check each other. Apple Vision returns its best reading and a few alternatives, with and without language correction. The CTC model scores every one of them, along with its own beam-search readings, by how well it explains the ink. Vision's readings get a fixed head start, and outside name fields, readings made of dictionary words get a small one too. All three bonuses were chosen on calibration pages. On those pages this raised word fields from 58% to 73% exact. Without Vision, the CTC model reads everything alone.

Beam search gives well-formed values a small scoring preference. That lets a plausible date beat a close alternative while keeping enough room to flag an unreadable date or ZIP for review.

### Review

The confidence model fits its scores on held-out NIST writers and held-out printed prompt slots (`hsf_4`, prompts 50 to 74). In the whole-form benchmark on simulated pages, 14 of 4,363 answers marked sure were wrong. The review screen shows one sheet at a time, cut into strips with what Tally read under the handwriting. Values Tally is sure of are approved when the sheet is saved. The rest are marked, and each needs an Enter, edit, or choice first. Shift+Enter accepts the marked answers left on one line of the form, if they are all on screen and none has a digit missing. Suggestions start with answers already checked for the same question, then the other readings. The browser holds back saving until every strip has been on screen, and the server refuses to approve an unsure value as part of a group.

A sheet is saved with one request in the background while the next one, already fetched, appears. If a save fails it is retried, and a refused sheet comes back with its answers kept. The request names the value the reviewer saw, so a reading that changed in the meantime is never approved unseen.

Checkbox detection requires a visible printed outline so a blank area on a misaligned page is marked for its own check.

### Added layouts

A layout is a blank page plus a box and a type for each answer. Scans are aligned to the blank by its printed words, which decide whether it is the right form, and by rule corners, which stop a page with all its words at the top from stretching. Tally then inpaints the blank's own ink out of each field before reading it, and reads a checkbox by how much darker it is than on the blank.

Built-in layouts are read the same way, against blank pages shipped in `eval/models/blanks/` (`tools/make_reader_blanks.py` draws them). Each field is read with a few pixels of margin below its box, because people write down onto the rule. On added layouts every written answer is marked unsure until someone turns on **Only ask about answers Tally is unsure of**, because the scores were not calibrated on their form. [docs/LAYOUTS.md](LAYOUTS.md) covers setup.

### Storage

One FastAPI process and a SQLite file support one reviewer on one computer. OCR runs outside write transactions, and image decoding runs off the event loop. Three pages are read at once, and a reviewer can check the first sheets while the rest are read.

## Failure behavior

A killed process goes on with the forms it had not read. A page that will not align gets no suggestions and is shown whole. A layout file with a mistake hides that layout only. If the model file cannot be loaded, the error is logged and other engines are used. If the encryption key is unavailable, retained uploads are refused. A second tab cannot overwrite a decision.

## Known limits

Layouts are one page each. Upright scans align directly; sideways (90°/270°) and upside-down (180°) scans retry rotated orientations during alignment. One user. Source images are ordinary files until review ends, and the encryption key sits beside the database, so use an encrypted disk. Sign-in sheets export one line per person when `people=true`; the API default is still one row per form.
