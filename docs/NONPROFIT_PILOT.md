# Nonprofit pilot kit

This guide is for running short, free pilots with local nonprofits that still handle stacks of paper signup sheets or intake forms. The goal is 5 to 10 organizations using Tally on real work and willing to share honest feedback.

## 1. Ten local nonprofit archetypes with heavy paper-form pain

| # | Archetype | Typical paper form | Why local-only matters | Easiest first batch |
| --- | --- | --- | --- | --- |
| 1 | Food pantries and mutual-aid hubs | Household intake cards, visit counts, ZIP codes, dietary checkboxes | Clients may be hesitant to have addresses or household sizes uploaded to a vendor | 10 to 20 pantry intake cards from one distribution day |
| 2 | Volunteer desks and tool libraries | Shift sign-in logs, hours worked, team name, badge or phone | Volunteers write phone numbers and emails on clipboards in noisy lobbies | One week of shift sign-in sheets |
| 3 | Thrift stores and donation drop-offs | In-kind donation receipts, item counts, donor contact info | Small shops rarely have an IT person or budget for enterprise OCR | 15 donation receipt slips from a weekend |
| 4 | Animal shelters and foster rescues | Adoption inquiries, foster applications, vaccination or intake checklists | Staff enter contacts into spreadsheets and mailing lists after adoption events | One Saturday adoption event's inquiry sheets |
| 5 | Youth after-school and sports programs | Registration forms, emergency contacts, allergy notes, permission boxes | Parent signatures and children's details stay strictly on the coordinator's laptop | One team roster of 10 to 15 registrations |
| 6 | Free and mobile clinics | Basic intake, preferred language, callback phone, visit reason checkboxes | Review HIPAA and encrypted-disk rules first; local processing avoids extra cloud vendors | Non-sensitive check-in or community survey sheets first |
| 7 | Senior and community centers | Class attendance sheets, meal headcounts, wellness check-in forms | Front-desk staff already have spreadsheets and need clean CSV/XLSX imports | One week of class or lunch sign-ins |
| 8 | Clothing closets and diaper banks | Family size, child ages, size checkboxes, pickup dates | Counts and sizes must stay accurate without retyping every Saturday stack | One distribution morning's request forms |
| 9 | ESL, literacy, and job-readiness programs | Placement intake, phone/email contact, schedule availability checkboxes | Coordinators move handwritten forms into Google Sheets or Mailchimp lists | One cohort's enrollment forms |
| 10 | Neighborhood, civic, and faith outreach groups | Event RSVPs, petition or interest sheets, newsletter signup clipboards | Rotating volunteers need a quick 2-minute sample and zero-account setup | One town hall or tabling event's signup pages |

## 2. Fifteen-minute live setup script

Run this on a screen share or in person on the laptop the organization actually uses.

- **0:00 to 2:00: Privacy and form check.** Ask what form hurts most and confirm it is one upright page (for multi-page packets, pick page 1 for the pilot). Explain plainly: Tally runs offline on their laptop, collects no analytics, deletes source scans after review, and encrypts reviewed field values on disk. Note that downloaded spreadsheets and backups are separate files they control.
- **2:00 to 6:00: Local install.** Copy `Tally-<version>.zip` to their computer, unzip it, and double-click **Start Tally**. `READ ME FIRST.txt` covers the warning a Mac or PC shows for unsigned downloads. The first start needs the internet; it took 21 to 31 seconds on a developer's Mac and will take longer on slow Wi-Fi. The Windows launcher has not been tried on a real PC, so test it on one before you visit. Intel Macs are not supported. For a source install, run `./dev.sh` instead. Confirm the status line reads `Ready. Form processing stays on this computer.` (On Linux, mention that names and free text need closer review without Apple Vision.)
- **6:00 to 9:00: Quick test or blank layout.** If they want a zero-risk warm-up, run **2-minute quick test (1 pantry form)** under **Practice with sample forms**. Otherwise click **Add a layout**, upload a blank PDF/PNG/JPG of their form, check box labels and types (`Count`, `Phone`, `ZIP code`, `Checkbox`), and save.
- **9:00 to 13:00: Real batch review and export.** Upload 3 to 5 filled copies (PDF, JPG, PNG, or WebP; iPhone HEIC photos work on a Mac; elsewhere, convert them to JPG). Drop them on the page and let Tally work out the form. Check one sheet together: press Enter on each answer marked **?**, fix the wrong ones, look over the rest, and choose **Save sheet**. For a sign-in sheet, keep **One line per person** checked. If the file is going into volunteer or donor software, check **Separate First Name and Last Name columns**. Export CSV or Excel, and open the file together to verify leading-zero ZIPs, phone numbers, and dates.
- **13:00 to 15:00: Cleanup and next step.** Delete the practice batch (showing the deletion confirmation). Show them that double-clicking **Start Tally** opens it again. Choose **Copy summary** on the finished batch so you both have the form count and review time, which contain no answers. Pick a date 7 days later for a 5-minute check-in on whether it saved time.

## 3. Outreach email (under 100 words)

Body word count: 86 words (91 words including the subject line).

```text
Subject: Free help digitizing [Form type]

Hi [First name],

I built Tally, a free tool that turns handwritten forms into clean Excel or CSV files on your own laptop. Your data never leaves the computer or goes to an AI vendor.

If [Org name] has a stack of [Form type] waiting to be typed up, I will happily run one batch with you live in 15 minutes for free. No catch, nothing to buy. You keep the spreadsheet either way.

Would a quick call next week be useful?

Best,
[Your name]
```

## 4. Two-question follow-up for a vouching quote

Send this after the organization has run at least one real batch on their own.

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
> — [Name], [Role], [Organization], [City] (permission granted on [YYYY-MM-DD])
