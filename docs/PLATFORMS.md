# Browser and desktop versions

Today Tally is a Python service on one computer, with web pages in front of it. This page records where the desktop and in-browser versions stand and what each still needs.

## One interface

The website's workspace, the desktop window and a future in-browser version should all show the same files: `frontend/app/app/page.tsx`, `frontend/public/app.js`, `review.js` and `layouts.js`. There is no separate desktop interface to maintain.

Every request the workspace makes goes through `localFetch` in `app.js`. That is the place to swap the Python service for an engine running in the page. The routes it calls are listed in `backend/app.py`.

## Desktop

`desktop/` is an Electron window around the local service. It starts the service, opens the workspace, and stops the service when you quit. Links to other sites open in your usual browser.

```bash
./dev.sh --setup-only
(cd frontend && npm ci && npm run build)
cd desktop
npm ci
npm start
```

It has been run on an Apple-chip Mac only. It needs a source checkout, so it is for development, not for giving to an organization. If `npm start` says Electron is missing, run `node node_modules/electron/install.js` once.

Before it can be an installable app:

- **Bundle Python.** The window uses `.venv` from the checkout. An installer has to carry its own Python and packages, or the reader has to move into the page (below).
- **Move the data.** Batches go to `.tally-data/` in the checkout. An installed app needs the operating system's own folder for app data.
- **Stop the service after a crash.** Quitting stops it. If the window is force-quit, the service keeps running until the computer restarts.
- **Sign it.** Without an Apple Developer ID and a Windows certificate, both systems warn people before they open it.
- **Test Windows and Linux.** Neither has been tried. Names and free text are read less well there, because Apple Vision is only on Macs.

## In the browser

The aim is to read forms on the visitor's own device, with nothing to install and nothing uploaded.

**Runtime: ONNX Runtime Web instead of TensorFlow.js.** The recognizer is already an ONNX file, and `onnxruntime-web` loads it unchanged. TensorFlow.js would need the model converted to its own format, and every newly trained model converted and checked again. Both can use the graphics card through WebGPU and fall back to the processor.

What has to be written in JavaScript, or compiled to WebAssembly:

| Step | Now | Notes |
| --- | --- | --- |
| Open PDFs and photos | `backend/imaging.py` | PDF.js can replace PyMuPDF, which is AGPL |
| Work out the form and line it up | `eval/identify.py`, `eval/alignment.py` | The hardest part. It uses OpenCV, which has a WebAssembly build |
| Clean up each line of writing | `normalize_line` in `eval/handwriting.py` | Must match the Python version closely, because the model was trained on its output |
| Run the model | `eval/models/handwriting.onnx` | 25 MB to download once, then cached |
| Pick and score readings | `rank_seen` in `eval/handwriting.py`, `eval/confidence.py` | Plain arithmetic |
| Keep batches | `backend/storage.py` | IndexedDB. Encryption and deletion need the same promises as [PRIVACY.md](PRIVACY.md) |
| Export | `backend/exporting.py` | The formula-escaping rules must carry over |

Apple Vision is not available to a web page, so the browser version reads with Tally's own model alone. The figures to compare against are in the "Without Apple Vision" column of [BENCHMARK.md](BENCHMARK.md#form-benchmark).

## Order of work

1. A stronger recognizer, still exported as ONNX with the same input and characters, so everything here can take it without changes.
2. The in-browser reader, checked against the Python one on the same fields until they agree.
3. The desktop app on top of that reader. It would then need no Python, which removes the largest item on the desktop list.
