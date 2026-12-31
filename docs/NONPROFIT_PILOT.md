# Nonprofit pilot kit

This guide is for running short, free pilots with local nonprofits that still handle stacks of paper sign-in sheets or intake forms. The target is 5 to 10 organizations trying Tally on real work and giving honest feedback.

## 1. Ten local nonprofit archetypes with heavy paper-form work

| # | Archetype | Typical paper form | Why local-only matters | Easiest first batch |
| --- | --- | --- | --- | --- |
| 1 | Food pantries and mutual-aid hubs | Household intake cards, visit counts, ZIP codes, dietary checkboxes | Clients may not want addresses or household sizes uploaded to a vendor | 10 to 20 pantry intake cards from one distribution day |
| 2 | Volunteer desks and tool libraries | Shift sign-in logs, hours worked, team name, badge or phone | Volunteers write phone numbers and emails on clipboards in noisy lobbies | One week of shift sign-in sheets |
| 3 | Thrift stores and donation drop-offs | In-kind donation receipts, item counts, donor contact info | Small shops rarely have an IT person or budget for enterprise OCR | 15 donation receipt slips from a weekend |
| 4 | Animal shelters and foster rescues | Adoption inquiries, foster applications, vaccination or intake checklists | Staff copy contacts into spreadsheets and mailing lists after adoption events | One Saturday adoption event's inquiry sheets |
| 5 | Youth after-school and sports programs | Registration forms, emergency contacts, allergy notes, permission boxes | Parent signatures and children's details stay on the coordinator's laptop | One team roster of 10 to 15 registrations |
| 6 | Free and mobile clinics | Basic intake, preferred language, callback phone, visit reason checkboxes | Review HIPAA and encrypted-disk rules first; local processing avoids extra cloud vendors | Non-sensitive check-in or community survey sheets first |
| 7 | Senior and community centers | Class attendance sheets, meal headcounts, wellness check-in forms | Front-desk staff already have spreadsheets and need clean CSV or Excel imports | One week of class or lunch sign-ins |
| 8 | Clothing closets and diaper banks | Family size, child ages, size checkboxes, pickup dates | Counts and sizes need to stay accurate without retyping every Saturday stack | One distribution morning's request forms |
| 9 | ESL, literacy, and job-readiness programs | Placement intake, phone and email contact, schedule availability checkboxes | Coordinators move handwritten forms into Google Sheets or Mailchimp lists | One cohort's enrollment forms |
| 10 | Neighborhood, civic, and faith outreach groups | Event RSVPs, petition or interest sheets, newsletter signup clipboards | Rotating volunteers need a short sample and zero-account setup | One town hall or tabling event's signup pages |

## 2. Fifteen-minute live setup script

Run this on a screen share or in person on the laptop the organization actually uses.

- 0:00 to 2:00, privacy and form check: Ask which paper form takes the most time and confirm it is one upright page (for multi-page packets, pick page 1 for the pilot). Explain how Tally handles files: it runs offline on their laptop, collects no analytics, deletes source scans after review, and encrypts reviewed field values on disk. Note that unreviewed source scans are not encrypted by Tally, so the laptop disk should be encrypted. Downloaded spreadsheets and backups are separate files they control.
- 2:00 to 6:00, local install: Copy `Tally-<version>.zip` to their computer, unzip it, and double-click Start Tally (`Start Tally.command` on a Mac with an Apple chip and macOS 13 or newer, or `Start Tally` on Windows 10 or 11). `READ ME FIRST.txt` covers the warning a Mac or PC shows for unsigned downloads. The first start needs the internet; it took 21 to 31 seconds on a developer's Mac and will take longer on slow Wi-Fi. The Windows launcher has not been tried on a real PC yet, so test it on one before you visit. Intel Macs are not supported. For a source install, run `./dev.sh` instead (or `PORT=8010 ./dev.sh` if port 8000 is busy). Confirm the status line reads `Ready. Form processing stays on this computer.` On Linux, mention that names and free text need closer review without Apple Vision.
- 6:00 to 9:00, quick test or blank layout: For a zero-risk warm-up, click `Try it` beside `2-minute quick test (1 pantry form)` under `Practice with sample forms` (it is open when no batches exist). You can also print `samples/demo_forms/volunteer_signin.pdf` or `samples/demo_forms/client_intake.pdf` (page 1 is the form, page 2 has tips), fill it in with a pen, and scan it. Otherwise click `Add a layout`, upload a blank PDF, PNG, JPG, or WebP of their form, check box labels and types (`Count`, `Phone`, `ZIP code`, `Checkbox`), and click `Save layout`. Leave `Only ask about answers Tally is unsure of` turned off for the first few batches.
- 9:00 to 13:00, real batch review and export: Upload 3 to 5 filled copies (PDF, JPG, PNG, or WebP, up to 15 MB per file; iPhone HEIC photos work on a Mac, and elsewhere should be converted to JPG). Drop them anywhere on the page and let `Work it out for me` identify the form. Check one sheet together: press `Enter` on each answer marked `?`, fix wrong ones, look over the rest of the sheet, and click `Save sheet`. For a sign-in sheet, keep `One line per person, without the empty lines` checked. If the file is going into volunteer or donor software, check `Separate First Name and Last Name columns, for volunteer or donor software`. Export CSV or Excel and open the file together to check leading-zero ZIP codes, phone numbers, and dates.
- 13:00 to 15:00, cleanup and next step: Delete the practice batch with the bin icon beside it to show the confirmation dialog. Show them that closing the small text window stops Tally, and double-clicking Start Tally opens it again. Click `Copy summary` on the finished batch so you both have the sheet count and active review time, with no names or answers. Pick a date 7 days later for a 5-minute check-in on whether it saved time.

## 3. Volunteer quick-start (one printable page)

Print just this section and tape it next to the scanner or laptop.

### Open Tally
- Packaged app: double-click `Start Tally.command` (Mac) or `Start Tally` (Windows). Keep the small text window open while you work; closing it stops Tally.
- Source install: run `./dev.sh`, then open `http://localhost:8000/app` in the browser. (If port 8000 is busy, run `PORT=8010 ./dev.sh`.)
- Look for `Ready. Form processing stays on this computer.` before adding real forms.

### Scan or photograph forms
- Use dark blue or black pen on plain white paper. Write inside each line or box.
- On a scanner, use 200 to 300 DPI. On a phone, hold flat in even light with all four corners visible. Sideways and upside-down pages turn upright automatically.
- Accepted files: PDF, PNG, JPG, or WebP (up to 15 MB each, 100 MB and 200 pages per batch). iPhone HEIC photos work on a Mac; convert them to JPG on Windows or Linux.

### Upload and check answers
1. Click `Choose scans or photos` (or drag files or paste an image onto the page). Leave the form set to `Work it out for me`.
2. Check one sheet at a time. Tally shows each reading under the handwriting and marks unsure answers with `?`.
3. Press `Enter` to accept a marked answer, or type over it. Look over the unmarked answers too, because `Save sheet` approves every answer on screen.
4. Watch for digit notes on ZIP codes (5 or 9 digits) and phone numbers (7, 10, or 11 digits). Use `Can’t read it` if handwriting cannot be read.
5. On multi-sheet sign-in batches, click `Same on every sheet` for an event name or date that repeats on the whole stack.

### Keyboard shortcuts
| Key | Action |
| --- | --- |
| `Enter` | Accept this answer and jump to the next `?` |
| `Shift+Enter` | Accept the rest of this line (when all of it is on screen) |
| `↓` / `↑` | Try the next or previous suggestion |
| `Tab` / `Shift+Tab` | Move to the next or previous box |
| `Space` | Check or uncheck a checkbox |
| `Esc` | Put back what Tally read |
| `Alt+1` to `Alt+3` | Pick suggestion 1, 2, or 3 |
| `Alt+Shift+N` | Jump to the next answer to check |
| `Alt+Shift+I` | Mark `Can’t read it` |
| `Alt+Shift+S` | Repeat this answer on every sheet |
| `Alt+Shift+U` | Undo last answer (or last saved sheet) |
| `Alt+Shift+P` | Go to the previous sheet |

On a Mac, `Alt` is the `Option` key. Click `All keys` in the bottom bar to see this list on screen.

### Export your spreadsheet
- Click `Download Excel` to keep leading zeros in ZIP codes (`02138`) and keep dates as written.
- Click `Download CSV` for Google Sheets or mailing lists, or `Copy rows` to paste under an existing sheet without repeating headers. (Check ZIP codes after pasting or opening CSV.)
- Check `One line per person, without the empty lines` on sign-in sheets. Add `Separate First Name and Last Name columns` when donor or volunteer software needs two columns, and double-check two-word or hyphenated names.
- Leave `Sheet number and how each answer was checked` unchecked unless you want `form_id`, `source_file`, and status columns. Use `Copy summary` to share counts and review time with no names or answers.

### If a scan looks wrong
- Message says pages do not match the form: pick the right form in `Which form is it?` and click `Read again`, or click `Add a blank copy of my form`. You can also click `Type the answers myself`.
- Unrecognized page at upload: select the form under `Which form is it?` and click `Read files` (or `Add a blank copy`).
- Blurry or unreadable single sheet: open the sheet count menu at top right, click `Delete this sheet`, rescan cleanly, and re-upload.
- Need to fix a saved sheet: open the sheet count menu at top right to jump back, or press `Alt+Shift+U` before scans are deleted.
- Message says Tally is not answering: check that the small text window is still open and retry.

### Quick privacy checklist
- [ ] Real forms are run on an approved, password-locked computer with an encrypted disk (unreviewed source scans are not encrypted by Tally).
- [ ] Practice runs use `Practice with sample forms` or blank demo sheets, never real client data.
- [ ] Exported Excel or CSV files are saved only to the organization's approved folder.
- [ ] Once the spreadsheet is saved safely, delete the batch in Tally with `Delete batch`.
- [ ] Delete downloaded copies, screenshots, and temporary files separately when they are no longer needed.

## 4. Printable demo forms

Two blank US-Letter forms sit in `samples/demo_forms/` for quick live walkthroughs. Page 1 is the form and page 2 has printing tips. Both use the exact geometry of Tally's built-in layouts, so filled copies of page 1 need no setup with `Work it out for me`:

- `samples/demo_forms/volunteer_signin.pdf`: matches `event_signin` (Event Name, Date, and 4 rows of Name, Phone, and ZIP; exports one row per person).
- `samples/demo_forms/client_intake.pdf`: matches `pantry_intake` (Date, household details, headcounts, dietary checkboxes, notes, and signature).

Regenerate them or write copies to another folder:

```bash
.venv/bin/python tools/make_sample_forms.py
.venv/bin/python tools/make_sample_forms.py --out path/to/folder
```

The original minimal blank PDFs (including `survey_8q.pdf`) stay in `frontend/public/forms/`.

## 5. Outreach email (under 100 words)

Body word count: 84 words (90 words including the subject line).

```text
Subject: Free help digitizing [Form type]

Hi [First name],

I built Tally, a free tool that turns handwritten forms into Excel or CSV files on your own laptop. Your data stays on the computer and never goes to an AI vendor.

If [Org name] has a stack of [Form type] waiting to be typed up, I will run one batch with you live in 15 minutes for free. No catch and nothing to buy. You keep the spreadsheet either way.

Would a quick call next week help?

Best,
[Your name]
```

## 6. Two-question follow-up for a vouching quote

Send this after the organization has run at least one real batch on its own.

```text
Subject: Quick check-in on Tally

Hi [First name],

Thanks again for trying Tally on your [Form type]. Two quick questions when you have a minute:

1. Roughly how long did reviewing that batch take compared with typing it by hand, and what tripped you up?
2. Would you be comfortable with me quoting a short paragraph from your answer (with your name, role, and [Org name]) on Tally's page and README? Yes or no is completely fine.

Best,
[Your name]
```

### Quote template

Do not publish any quote without written permission from the person quoted.

> [Placeholder: replace with a real signed 1-paragraph quote after a completed pilot, including the form type, approximate batch size, and what worked or still needed fixing.]
>
> [Name], [Role], [Organization], [City] (permission granted on [YYYY-MM-DD])
