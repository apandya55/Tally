# Tally

Tally turns handwritten forms into spreadsheets on your computer. Upload a scan, check each answer against the original handwriting, and export the reviewed values as CSV or Excel.

![Reviewing numbers beside the original handwriting](docs/images/quick-check.png)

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

On a Mac, `dev.sh` builds the Apple Vision helper if the Xcode command line tools are installed. Tesseract is an optional fallback. With Docker, `docker compose up --build` serves the app on localhost.

## Use it

Print a [pantry intake, event sign-in, or survey form](frontend/public/forms/), or choose **Add a layout** and upload a blank copy of your own. Check the fields Tally found and edit their names before saving the layout. [Adding your own form](docs/LAYOUTS.md)

Scan the filled pages at 200 to 300 DPI or photograph them, then upload a PDF, PNG, JPG, or WebP. Check the values and export one row per form.

Tally deletes source scans when review finishes. Field values stay encrypted on disk until you delete the batch. [Data handling](docs/PRIVACY.md) · [Export format](docs/EXPORT.md)

## Handwriting recognition

On 2,000 cropped number fields from NIST, Tally read 90% exactly. On 500 simulated full pages with Apple Vision enabled, it read 77.8% of number fields exactly. Names and free text are harder, especially on low-resolution scans. The [benchmark notes](docs/BENCHMARK.md) describe the datasets and results.

See the [architecture notes](docs/ARCHITECTURE.md) for the OCR pipeline and the [development guide](CONTRIBUTING.md) to work on the app.

## License

Tally's own source code is [MIT-licensed](LICENSE).

The assembled application and Docker image bundle **PyMuPDF** for PDF support (dual-licensed under **GNU AGPL-3.0** or an Artifex commercial license) and fonts with their own license terms. Distributing the assembled app or image without a commercial PyMuPDF license is subject to AGPL-3.0. See [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) for component notices. NIST Special Database 19 is in the public domain.
