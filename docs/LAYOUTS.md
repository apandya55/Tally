# Adding your own form

Tally can read any one-page form printed from the same file each time. Give it a blank copy once. After that, drop filled copies on the workspace like any other scans, and Tally recognizes them.

## In the workspace

1. Choose **Add a layout** and pick a blank copy as a PDF, PNG, JPG, or WebP. Use the file you print from when you can. A fillable PDF already says where its fields are, and an ordinary PDF includes the label text.
2. Check the suggested boxes. Each one should cover the space where people write, or the printed square for a checkbox. Drag to move a box, pull a corner to resize it, and drag on empty paper to draw another.
3. Check the names and types. Names become spreadsheet columns, in the order shown.
4. Choose **Save layout**, then upload filled copies.

For a form with several pages, add one layout per page. You can upload them together, and Tally makes a batch for each page of the form.

| Type | Use it for |
| --- | --- |
| `free_text`, `name`, `address`, `email` | Words |
| `integer` | Counts of one to three digits |
| `digits` | Longer numbers and IDs made only of digits |
| `date`, `phone`, `zip` | Values with those shapes |
| `checkbox` | One printed square or circle |

## Sign-in sheets and other tables

Upload the blank sheet the same way. Tally finds each cell of a ruled table and names it from its column heading and line, such as `Phone (row 3)`. Keep the `(row 3)` part: it is how each line becomes its own spreadsheet row. A layout holds up to 200 fields, so a sheet can have 25 lines of 8 columns.

Empty cells are approved when you save the sheet, and you still see every one. Check each written answer, individually or by line, unless you turn on **Only ask about answers Tally is unsure of**.

## As a file

Each layout is a folder in the data directory:

```text
.tally-data/layouts/volunteer-hours-3fa91c/
  blank.png
  layout.json
```

```json
{
  "title": "Volunteer hours",
  "quick_check": false,
  "fields": [
    { "id": "name", "label": "Name", "type": "name", "box": [0.10, 0.18, 0.45, 0.04] },
    { "id": "hours", "label": "Hours", "type": "integer", "box": [0.60, 0.18, 0.12, 0.04] },
    { "id": "returning", "label": "Returning volunteer", "type": "checkbox", "box": [0.10, 0.27, 0.018, 0.014] }
  ]
}
```

A box is left, top, width, and height, as fractions of the page. Keep an `id` the same when you rename a field so API exports keep their columns. Tally picks up edits to this file on the next page load. If the file has a mistake, that layout stays out of the list until you fix it.

**Export** saves the blank page and settings as one `.tally.json` file. Choose that file in **Add a layout** on another computer.

## When Tally asks

This starts off, so you accept every written answer yourself. Its scores were calibrated on simulated pages with NIST handwriting and tested on Tally's own layouts. Review a few batches of your form first. If the readings hold up, edit the layout and turn on **Only ask about answers Tally is unsure of**. Tally then marks only the answers it is unsure of, and saving the sheet approves the rest. In `layout.json` this is `quick_check`. Your form may do worse than the simulated pages it was tested on. [How that was measured](BENCHMARK.md#added-layouts)

## What works best

- Print, fill, and scan copies of the same version. If the form changes, add the new version.
- Leave some printed text on every part of the page. Tally lines up scans by their words, rules, and corners, and warns you about pages with few words.
- Dark ink on white paper, scanned at 200 to 300 DPI. Phone photos work when the page is flat and fills the frame.
- Use an unfilled copy as the blank. Tally removes anything printed on the blank before it reads an answer, and the blank stays in the data folder as an ordinary image.

A scan that does not line up gets no suggestions and is shown whole, so you can still type its answers. Sideways (90°/270°) and upside-down (180°) scans are turned upright for you. Circled words and answers written outside their boxes are not read reliably.
