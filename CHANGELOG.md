# Changelog

## Unreleased

- Better handwriting reading. On the held-out whole-form test, exact matches rose from 77.8% to 87.4% for number fields and from 56.7% to 71.3% for word fields.
  - A larger recognizer (6.4M parameters, up from 2M), trained with blur, folds, stains, and faded contrast like cheap scanners produce. Cropped NIST numbers: 90.0% to 91.3%.
  - Apple Vision and the recognizer check each other: Vision proposes readings and the recognizer scores them against the ink.
  - Built-in layouts align and read through the added-layout path. No test page failed to align, down from 20 of 500.
  - Fields are read with a little margin below the box.
- Added layouts: upload a blank copy of any one-page form, check the suggested fields, and read filled copies. Layouts are JSON files you can edit, export, and import.

## 0.4.0

- Added a handwriting recognizer trained on NIST SD19. Exact matches for number fields rose from 54.9% to 76.2% on the same 210 simulated pages.
- Added a calibrated confidence score and a quick check that groups high-confidence values by form.
- Added checks for request origins and host names to block cross-site uploads and DNS rebinding. Bound the Docker Compose port to localhost.
- Boxes now need a visible outline before they are read.
- Decoding no longer blocks the server, and deleting a form during extraction no longer counts it as processed.
- Removed the simulated OCR evaluation, the dev-server CORS allowance, and stale tests.
- Updated to Next.js 16 and React 19.

## 0.3.0

- Local upload, focused field review, encrypted storage, and CSV/XLSX export for three printed layouts.
