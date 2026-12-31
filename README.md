# Tally

Tally turns handwritten paper forms into CSV or Excel spreadsheets on your own computer. Drop in scans or phone photos, check what Tally read under each line of handwriting, and export one row per form. Sign-in sheets export one row per person. No cloud upload, account, or subscription.

![Checking a sign-in sheet, with what Tally read under the handwriting](docs/images/review.png)

## Live site and browser demo

The static site is hosted at [tally-eight-pi.vercel.app](https://tally-eight-pi.vercel.app).

- [Home](https://tally-eight-pi.vercel.app): interactive comparison slider, custom layout preview, benchmark summary, and setup steps.
- [Browser demo](https://tally-eight-pi.vercel.app/demo): check a pantry intake form built from NIST handwriting samples.
- [Help](https://tally-eight-pi.vercel.app/help) and [Privacy](https://tally-eight-pi.vercel.app/privacy): setup, keyboard shortcuts, retention, and deletion details.

Real uploads, local OCR, saved batches, and exports require the local Python service. On the hosted site, `/app` links to the browser demo and local setup instructions.

## Run locally

**Without developer tools:** `python tools/build_release.py` makes `dist/Tally-<version>.zip`. On another computer, unzip it and double-click **Start Tally**. The first start downloads a private copy of what Tally needs and checks it against pinned hashes. It works on Macs with an Apple chip and macOS 13 or newer. The Windows launcher has not been tried on a real PC yet.

**From source:** macOS or Linux, with Python 3.12+ and Node.js 20.9+. (On Windows, use Docker Desktop or WSL2.)

```bash
git clone https://github.com/apandya55/Tally.git
cd Tally/frontend
npm ci
npm run build
cd ..
./dev.sh
```

Open [http://localhost:8000/app](http://localhost:8000/app). When no batches exist yet, **Practice with sample forms** is open. Choose **Try it** beside **2-minute quick test (1 pantry form)** to go through reading, review, and export without real client data. Later runs only need `./dev.sh`. Use `PORT=8010 ./dev.sh` if port 8000 is busy.

On macOS, `dev.sh` compiles the Apple Vision helper when the Xcode command line tools are installed. Tesseract is an optional fallback (`brew install tesseract` or `sudo apt-get install tesseract-ocr`). With Docker, run `docker compose up --build` and open `http://127.0.0.1:8000/app`.

Copy `.env.example` to `.env` to override defaults such as `TALLY_DATA_DIR`, `TESSERACT_CMD`, `TALLY_VISION_COMMAND=off`, `TALLY_ACCESS_TOKEN`, or `TALLY_ALLOWED_HOSTS`.

## For nonprofits and pilot setups

Read [`docs/NONPROFIT_PILOT.md`](docs/NONPROFIT_PILOT.md) for ten local nonprofit use cases, a 15-minute live setup script, a short outreach email, and a follow-up template for gathering real feedback.

Drop in a stack and Tally works out which form each page is. A mixed stack becomes one batch per form.

If you are setting up a custom form, print a [built-in blank form](frontend/public/forms/) or click **Add a layout** and upload a blank PDF, PNG, JPG, or WebP of your own. Sideways and upside-down scans are turned upright for you. iPhone HEIC photos open directly on a Mac; on other computers, convert them to JPG first.

Exports work in Excel, Google Sheets, and Mailchimp:

- **CSV**: UTF-8 with a byte order mark for Excel, formula-injection escaping, and intact phone formats.
- **Excel (.xlsx)**: all text cells formatted as text so leading-zero ZIP codes (`02138`) and dates are not altered.
- **Copy rows**: copies the answers without headings, to paste under the last row of a spreadsheet you already keep.
- **One line per person**: on sign-in sheets, each filled line on the page becomes its own row, with the event and date repeated. Empty lines are skipped.
- **Answers first**: downloads from the workspace hold only the answers. Check **Sheet number and how each answer was checked** to add those columns.
- **First and last names**: optional extra columns for volunteer or donor software. The name as written stays beside them.

Tally deletes uploaded source scans when review finishes. Field values remain encrypted on disk with a local Fernet key until you delete the batch. [Data handling](docs/PRIVACY.md) · [Export format](docs/EXPORT.md) · [Custom layouts](docs/LAYOUTS.md)

## Handwriting accuracy

On 2,000 cropped number fields from NIST (`hsf_4`, prompts 75 to 99), Tally read 91.3% exactly (Apple Vision: 69.8%, Tesseract: 11.3%). On 500 simulated full pages with Apple Vision enabled, it read 87.8% of number fields and 74.6% of word fields exactly; of the answers it marked sure, 4,349 of 4,363 (99.7%) were right. Names and free text still need closer checking, especially on low-resolution scans.

Tally took ~30% less time than typing on 50 event sign-in sheets. See [`docs/BENCHMARK.md`](docs/BENCHMARK.md) for splits, confidence calibration, and limits.

## Deploy the static site to Vercel

[vercel.json](vercel.json) builds `frontend/out` from the repository root with clean URLs enabled, and [.vercelignore](.vercelignore) excludes Python code, local data, sample images, and caches.

The **Request a free 15-min setup** button writes to the address in `PILOT_EMAIL`. `frontend/lib/site.ts` reads `NEXT_PUBLIC_SITE_URL` or falls back to Vercel's production URL.

```bash
npx vercel --prod
```

## Project layout

| Path | Purpose |
| --- | --- |
| `backend/` | FastAPI server, uploads, encryption, and CSV/Excel export |
| `eval/` | Page alignment, field detection, ONNX handwriting model, and confidence model |
| `frontend/` | Next.js static site, browser demo, and workspace scripts (`public/app.js`, `public/review.js`, `public/layouts.js`) |
| `desktop/` | Early Electron window around the same pages, run from source ([plan](docs/PLATFORMS.md)) |
| `samples/` | Built-in practice batches including the 1-form quick test |
| `tests/` | Automated pytest suite for exports, messy inputs, and end-to-end flows |
| `docs/` | Architecture, benchmarks, custom layouts, privacy, export format, and pilot kit |

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), [`CHANGELOG.md`](CHANGELOG.md), and [`CONTRIBUTING.md`](CONTRIBUTING.md) for internals and development.

## License

Tally's source code is [MIT-licensed](LICENSE). The assembled application and Docker image bundle **PyMuPDF** (dual-licensed under **GNU AGPL-3.0** or an Artifex commercial license) and fonts with their own license notices. See [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md). NIST Special Database 19 is in the public domain.
