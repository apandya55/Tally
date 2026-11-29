# Tally

Tally turns handwritten forms into spreadsheets on your computer. Upload a scan, check each answer against the original handwriting, and export the reviewed values as CSV or Excel.

![Reviewing numbers beside the original handwriting](docs/images/quick-check.png)

## Live site and browser demo

The static site is deployed on Vercel at [tally-eight-pi.vercel.app](https://tally-eight-pi.vercel.app).

- [Home](https://tally-eight-pi.vercel.app): interactive handwriting slider, benchmark breakdown, custom layout preview, and setup commands.
- [Browser demo](https://tally-eight-pi.vercel.app/demo): try quick check and field-by-field review on a pantry intake form built from NIST handwriting samples.
- [Help](https://tally-eight-pi.vercel.app/help) and [Privacy](https://tally-eight-pi.vercel.app/privacy): setup, keyboard shortcuts, retention, and deletion details.

Uploading scans, running OCR, saving batches, and exporting spreadsheets require the local Python service. On the hosted site, `/app` points to the browser demo and local setup instructions.

## Run locally

macOS or Linux, with Python 3.12+ and Node.js 20.9+.

```bash
git clone https://github.com/apandya55/Tally.git
cd Tally/frontend
npm ci
npm run build
cd ..
./dev.sh
```

Open [http://localhost:8000/app](http://localhost:8000/app) and try **Practice with sample forms**. Later runs need only `./dev.sh`. Use `PORT=8010 ./dev.sh` if the port is busy.

On a Mac, `dev.sh` builds the Apple Vision helper if the Xcode command line tools are installed. Tesseract is an optional fallback (`brew install tesseract` on macOS, `sudo apt-get install tesseract-ocr` on Debian or Ubuntu). With Docker, `docker compose up --build` serves the app at `http://127.0.0.1:8000`.

Copy `.env.example` to `.env` if you want to override defaults such as `TALLY_DATA_DIR`, `TESSERACT_CMD`, `TALLY_VISION_COMMAND=off`, `TALLY_ACCESS_TOKEN`, or `TALLY_ALLOWED_HOSTS`.

## Use it

Print a [pantry intake, event sign-in, or survey form](frontend/public/forms/), or choose **Add a layout** and upload a blank copy of your own. Check the fields Tally found and edit their names before saving the layout. [Adding your own form](docs/LAYOUTS.md)

Scan the filled pages at 200 to 300 DPI or photograph them, then upload a PDF, PNG, JPG, or WebP file (up to 15 MB per file and 100 MB per batch). Review the values beside the handwriting and export one row per form.

Tally deletes source scans when review finishes. Field values stay encrypted on disk with a local Fernet key until you delete the batch. [Data handling](docs/PRIVACY.md) · [Export format](docs/EXPORT.md)

## Deploy the site to Vercel

[vercel.json](vercel.json) builds the static Next.js export (`frontend/out`) from the repository root with clean URLs enabled, and [.vercelignore](.vercelignore) excludes Python code, local data, sample images, and build caches from the upload.

During Vercel builds, `frontend/lib/site.ts` reads `NEXT_PUBLIC_SITE_URL` or falls back to `VERCEL_PROJECT_PRODUCTION_URL` / `VERCEL_URL` so canonical and Open Graph URLs point to the deployed origin. Locally, it falls back to `http://localhost:8000`.

```bash
npx vercel --prod
```

Vercel hosts the marketing site, documentation pages, and browser demo. To use `/app` for real form uploads and OCR, run the Python backend locally via `./dev.sh` or Docker.

## Handwriting recognition

On 2,000 cropped number fields from NIST (`hsf_4`, prompts 75 to 99), Tally read 90.0% exactly, compared with 69.8% for Apple Vision and 11.3% for Tesseract. On 500 simulated full pages with Apple Vision enabled, it read 77.8% of number fields and 56.7% of word fields exactly; in quick check, 99.3% of values (3,875 of 3,902) were correct. Names and free text are harder, especially on low-resolution scans. The [benchmark notes](docs/BENCHMARK.md) describe the datasets, calibration, and limits.

See the [architecture notes](docs/ARCHITECTURE.md) for the OCR pipeline, [the changelog](CHANGELOG.md) for release history, and the [development guide](CONTRIBUTING.md) to work on the app.

## Project layout

| Path | Purpose |
| --- | --- |
| `backend/` | FastAPI server, uploads, local encryption, and CSV/Excel export |
| `eval/` | Page alignment, field box detection, ONNX handwriting model, and confidence model |
| `frontend/` | Next.js static site, browser demo, and workspace scripts (`public/app.js`, `public/layouts.js`) |
| `research/` | NIST SD19 extraction, training, calibration, and benchmark scripts |
| `samples/` | Built-in practice batches |
| `docs/` | Architecture, benchmarks, custom layouts, privacy, and export format |

## License

Tally's own source code is [MIT-licensed](LICENSE).

The assembled application and Docker image bundle **PyMuPDF** for PDF support (dual-licensed under **GNU AGPL-3.0** or an Artifex commercial license) and fonts with their own license terms. Distributing the assembled app or image without a commercial PyMuPDF license is subject to AGPL-3.0. See [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) for component notices. NIST Special Database 19 is in the public domain.
