# CSV and Excel export

Once you finish reviewing a batch, Tally exports one row per form, or one row per person for sign-in sheets. Downloads from the workspace contain only the answers unless you check **Sheet number and how each answer was checked**.

## Sign-in sheets

A page with one person per line, such as a volunteer sign-in sheet or a visit log, exports one spreadsheet row for each filled line. In the workspace this is on by default (**One line per person, without the empty lines**). In the API, pass `people=true`.

- Answers written once on the page, such as the event name and date, repeat on every row.
- Empty lines are skipped. A line with only unticked checkboxes counts as empty. A line marked illegible is kept, because someone signed it.
- `sheet_row` gives the line on the paper, so you can find the original. It appears when you check **Sheet number and how each answer was checked**.
- A sheet nobody signed keeps one row, so the page is not lost.

Tally recognizes these sheets by their field names: `Name (row 1)`, `Name (row 2)`, or `1: Name`, `2: Name` when the lines are numbered on the paper. **Add a layout** names table cells this way for you. If you rename a column, rename it on every line and keep the `(row 1)` part.

## Columns

With **Sheet number and how each answer was checked** checked, and by default in the API, every file includes:

- `form_id` identifies the form in Tally.
- `source_file` contains a label such as `Form 1`. Tally discards the uploaded filename.
- One column per field contains the reviewed answer. The columns follow the order of the paper form.
- Each `<field>__status` column contains `confirm`, `correct`, `blank`, or `illegible`.

Status columns follow all the answers. API exports that use field IDs also add `<field>__confidence` columns at the end.

For example, a field labelled `First name` appears as `First name` and `First name__status`. On layouts you add, the labels are the field names you chose. Duplicate labels receive a numeric suffix so columns cannot overwrite one another. Different layouts produce different columns.

The workspace uses field labels as headings. The API uses stable field IDs by default. Pass `headings=labels` for readable headings, `include_meta=false` to omit `form_id`, `source_file`, and `*__status` columns (useful for Mailchimp or mailing-list imports), or `columns` for a custom mapping. The workspace leaves those columns out unless you ask for them.

## First and last names

Check **Separate First Name and Last Name columns**, or pass `split_names=true` in the API, when the file is going into software that wants two columns. The name as written keeps its own column. The first word becomes the first name and the rest becomes the last name, unless the name was written as `Last, First`. This is a guess: check people with a middle name, a two-word first name, or two last names. Forms that already ask for first and last names separately are left alone.

## Example

```csv
form_id,source_file,First name,First name__status
61d02cf31b74,Form 1,MaRiA O'Neil,correct
```

The primary field column contains the value as shown to the reviewer, including capitalization and punctuation. Blank and illegible decisions have an empty value and their corresponding status. Dates and other field types are not silently reformatted for export. Checkbox fields contain `checked` or `unchecked`.

Tally removes control characters and prefixes CSV values that could run as formulas (including leading-whitespace formulas or bare `+`/`-`) with an apostrophe. A phone number such as `+1 555-0101` keeps its original format. Excel files bold the header row and store answers as text, which preserves leading zeros in ZIP codes and prevents automatic date reformatting. A spreadsheet program may still drop leading zeros when opening a CSV directly.

## Files and handling

**Copy rows** puts the same rows on the clipboard without the headings, as text and as a table whose cells are marked as text. Check that ZIP codes kept their first zero after pasting, because each spreadsheet program handles pasted cells its own way.

Workspace CSV files use UTF-8 with a byte order mark so Excel reads accented characters. Save CSV and XLSX exports to an approved location. Manage shared copies and backups separately.

Export names follow `tally-<batch-id>-<timestamp>.csv` or `.xlsx`. Tally does not keep an export history. If a reviewer corrects data later, export a new file and handle the old copy according to the organization's retention policy.

See [`PRIVACY.md`](PRIVACY.md) for the limits of local retention and deletion.
