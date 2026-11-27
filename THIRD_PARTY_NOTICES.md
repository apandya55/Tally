# Third-Party Notices and Distribution Terms

Tally's own source code in this repository is licensed under the [MIT License](LICENSE).

When Tally is assembled as a Python application or Docker image with its default dependencies and bundled assets, the combined distribution includes third-party software and fonts governed by their own licenses:

## PDF processing (`pymupdf`)

- **Package:** `pymupdf` (imported as `fitz` in `backend/imaging.py`, `backend/forms.py`, `eval/detect.py`, and `tools/make_blank_forms.py`)
- **License:** Dual-licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0)** or a separate **Artifex Commercial License** ([PyMuPDF licensing terms](https://pymupdf.readthedocs.io/en/2.0/about.html)).
- **Distribution impact:** Because the default `requirements.txt` and `Dockerfile` install and use `pymupdf`, distributing the assembled application or Docker image (or running it as a network service for users) without an Artifex commercial license is governed by the terms of **GNU AGPL-3.0**.

## Bundled fonts

DejaVu Sans Mono supplies the printed labels in Tally's built-in forms. Its [license notice](tools/synth/fonts/LICENSE_DEJAVU) accompanies the font.

The following fonts use the **SIL Open Font License, Version 1.1**.

- **DM Sans** (`frontend/app/fonts/dm-sans-latin.woff2`) — notice in [`frontend/app/fonts/dm-sans-OFL.txt`](frontend/app/fonts/dm-sans-OFL.txt)
- **JetBrains Mono** (`frontend/app/fonts/jetbrains-mono-latin.woff2`) — notice in [`frontend/app/fonts/jetbrains-mono-OFL.txt`](frontend/app/fonts/jetbrains-mono-OFL.txt)
- **Caveat, Kalam, Patrick Hand** (`tools/synth/fonts/`) — notices in [`tools/synth/fonts/OFL-CAVEAT.txt`](tools/synth/fonts/OFL-CAVEAT.txt), [`tools/synth/fonts/OFL-KALAM.txt`](tools/synth/fonts/OFL-KALAM.txt), and [`tools/synth/fonts/OFL-PATRICKHAND.txt`](tools/synth/fonts/OFL-PATRICKHAND.txt)

## Other runtime libraries and datasets

- Python runtime dependencies in `requirements.txt` (`fastapi`, `uvicorn`, `python-multipart`, `cryptography`, `pillow`, `numpy`, `opencv-python-headless`, `pytesseract`, `openpyxl`) and frontend dependencies in `frontend/package-lock.json` (`next`, `react`, `lucide-react`, `@radix-ui/react-slot`, `clsx`, `tailwind-merge`, `class-variance-authority`) are distributed under permissive open-source licenses (MIT, BSD, Apache-2.0, PSF-2.0, HPND, or ISC).
- **NIST Special Database 19**, used for model training and benchmarks, is in the public domain.
