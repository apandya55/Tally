# CSV and Excel export

Once you finish reviewing a batch, Tally exports one row per form. Downloads from the workspace contain the reviewed answers and their statuses.

## Columns

Every file includes:

- `form_id` identifies the form in Tally.
- `source_file` contains a label such as `Form 1`. Tally discards the uploaded filename.
- One column per field contains the reviewed answer. The columns follow the order of the paper form.
- Each `<field>__status` column contains `confirm`, `correct`, `blank`, or `illegible`.

Status columns follow all the answers. API exports that use field IDs also add `<field>__confidence` columns at the end.

For example, a field labelled `First name` appears as `First name` and `First name__status`. On layouts you add, the labels are the field names you chose. Duplicate labels receive a numeric suffix so columns cannot overwrite one another. Different layouts produce different columns.

The workspace uses field labels as headings. The API uses stable field IDs by default. Pass `headings=labels` for readable headings or `columns` for a custom mapping.

## Example

```csv
form_id,source_file,First name,First name__status
61d02cf31b74,Form 1,MaRiA O'Neil,correct
```

The primary field column contains the value as shown to the reviewer, including capitalization and punctuation. Blank and illegible decisions have an empty value and their corresponding status. Dates and other field types are not silently reformatted for export. Checkbox fields contain `checked` or `unchecked`.

Tally removes control characters and prefixes CSV values that could run as formulas with an apostrophe. A phone number such as `+1 555-0101` keeps its original format. Excel files store answers as text, which preserves leading zeros in ZIP codes. A spreadsheet may drop those zeros when opening a CSV.

## Files and handling

Workspace CSV files use UTF-8 with a byte order mark so Excel reads accented characters. Save CSV and XLSX exports to an approved location. Manage shared copies and backups separately.

Export names follow `tally-<batch-id>-<timestamp>.csv` or `.xlsx`. Tally does not keep an export history. If a reviewer corrects data later, export a new file and handle the old copy according to the organization's retention policy.

See [`PRIVACY.md`](PRIVACY.md) for the limits of local retention and deletion.
