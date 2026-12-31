# Changelog

## Unreleased

- A calmer workspace. New scans and your layouts are on the left, and the batches to check are on the right. Practice forms start with one click and fold away once you have a batch.
- The review screen gives the website's menu bar back to the sheet, and a batch with one sheet no longer shows sheet arrows or a count.
- Export options sit right under the download buttons.
- A shorter home page that says each thing once, and a help page with the review keys in a table.
- An early desktop window for developers, in `desktop/`. [docs/PLATFORMS.md](docs/PLATFORMS.md) has the plan for desktop and in-browser versions.

## 0.6.0

- A new review screen. You check a whole sheet at once, with what Tally read under each line of handwriting. A **?** marks the answers it isn't sure of. Enter accepts one and moves to the next, typing replaces it, and one save approves the rest of the sheet.
- The next sheet is already loaded when you save, and saving happens in the background. If a save fails, Tally tries again and keeps your answers.
- You can start checking as soon as the first sheet is read. Before, a batch opened only once every sheet was done.
- No form to pick. Tally works out which form each page is, in any rotation, and splits a mixed stack into one batch per form.
- Unsure answers come with up to three suggestions: answers you checked on earlier sheets, then other readings. They narrow as you type, and the down arrow steps through them.
- **Shift+Enter** accepts the rest of a line at once.
- **Same on every sheet** fills in an answer such as the event name across the batch.
- **Undo** takes back the last answer or the last saved sheet.
- **Copy rows** copies the answers to paste under the last row of a spreadsheet you already keep. Tally remembers your export choices.
- Drop or paste files anywhere on the workspace, or on the finish screen to start the next stack, and the batch list shows how many sheets are left to check.
- Tally reads several pages at once and skips a second reading of numbers that already meet the confidence threshold.
- The confidence score now covers words as well as numbers, so a clear name or address can be approved with the sheet.
- Tally no longer asks about a plain yes or no it is sure of, and writes amounts one way: "9mi" becomes "9 mi".
- On added sign-in sheets, empty cells no longer need a check of their own.
- A blank form without a title takes its layout name from the file.
- The browser demo works like the new review screen.
- If Apple's text recognition fails to load on a busy Mac, Tally starts it again. Before, it stayed off until Tally was restarted.
- In CSV files, an answer that a spreadsheet could run as a formula now always gets an apostrophe in front, including short ones such as `+1-2` and `-5`. Phone numbers such as `+1 555-0101` stay as written.
- A very long, thin PDF page is scaled down before it is read, and a blank form too narrow to use gets a clear message instead of a server error.
- The local database uses SQLite's write-ahead log, so a sheet can be opened while another one is being saved.
- The nonprofit pilot kit has a 15-minute setup script, a one-page volunteer guide and two blank forms to print.
- Added a time result: ~30% less time than typing on 50 event sign-in sheets. It was timed before this release.

## 0.5.0

- Review points out ZIP codes and phone numbers with the wrong number of digits, and never puts them in quick check.
- On a Mac, the text reader loads when Tally opens instead of on the first form, and a slow first load no longer drops an answer.
- Photo warnings now name the answers that are cut off, and no longer appear when the whole form is in the picture.
- iPhone HEIC photos open directly on a Mac.
- The nine practice forms now use real handwriting from NIST instead of handwriting fonts, with a clean scan, a phone photo and a faint copy of each form.
- The demo household has believable numbers.
- Plainer wording while forms are being read, checked and downloaded.
- Uploading under the wrong form now says so, suggests the layout the pages match, and reads them again without a new upload.
- Workspace downloads contain only the answers by default. **Add review details** brings back the form number and status columns. API defaults are unchanged.
- Optional First Name and Last Name columns, beside the name as written.
- The export screen says how many answers marked illegible are blank in the file.
- Sign-in sheets: one spreadsheet row per person instead of one very wide row per page. Empty lines are skipped and can be confirmed together during review.
- Clearer names for table cells on added layouts. Headings printed in two rows are read together ("FNS Yes"), answers stacked beside a line number stay with that person, and a label in its own box no longer gets an answer box drawn over it. Tested on North Carolina's TEFAP-3 mobile distribution sheet (February 2026): all 64 cells for its 8 households are named correctly.
- A download for people without developer tools: unzip and double-click **Start Tally** (Apple-chip Macs; the Windows launcher is untested on a real PC).
- **Copy summary** on a finished batch gives the form count, people, corrections, and review time, with no answers.
- The quick test uses real handwriting from the public NIST collection instead of a computer font.
- Better handwriting reading. On 500 simulated full pages by held-out writers, exact matches rose from 77.8% to 87.4% for number fields and from 56.7% to 71.3% for word fields.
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
