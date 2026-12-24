# Privacy and data handling

Tally runs on one computer. Before using organizational data, agree on who may review it, where the files and exports will live, and when to delete them. The organization remains responsible for assessing GDPR, CCPA, HIPAA, and other compliance requirements.

## What stays local

Tally serves the browser and runs its built-in text recognition on the same computer. It collects no analytics. A Content Security Policy limits connections from the browser to the Tally server. By default, the server accepts only localhost host names and same-origin requests. If you configure an OCR command, check where it processes files before uploading data.

The default data directory is `.tally-data/` in the project folder. Set `TALLY_DATA_DIR` before starting Tally to use a different location. Keep that folder on an encrypted disk with access limited to the people who need it.

After a review, Tally shows a summary with counts and active review time. The time is kept in that browser until you delete the batch. The summary holds no answers, and it leaves the computer only if someone copies it.

## Retention

New uploads use **Delete after review**. Tally removes source images when you finish checking all required fields or delete the last unreviewed form. It keeps encrypted field values and review history until you delete the batch, so you can export or make corrections later. Undoing a decision after review leaves the source images deleted.

iPhone HEIC photos are converted by a macOS tool that only works on files, so the photo is written to a private temporary folder for a moment and deleted once it is converted. Workspace sample batches stay in process memory and disappear when deleted or when Tally stops. Existing batches preserve their original retention settings, shown in review. API clients can select memory-only storage. Keep-until-deleted storage requires the operator to set `TALLY_ALLOW_KEEP_UNTIL_DELETED=1`.

Tally deletes data based on review status and your actions. Delete downloaded spreadsheets, backups, screenshots, and shared copies separately.

Layouts you add stay in the data directory until you delete them. Their blank pages are ordinary images, so upload an unfilled copy. An exported layout file contains the blank page and field names, with no answers.

## Encryption and limits

Retained extracted values and review history are encrypted with a local Fernet key when the `cryptography` dependency is available. Tally refuses retained uploads if it cannot create or load that key. The key is stored in the data directory with restrictive file permissions. If the key is lost, Tally cannot decrypt the retained values.

Source images are not encrypted by Tally. Use an encrypted system disk, a private user account, and a restricted data directory. Memory-only batches are held in application memory and are not a substitute for a secure computer.

Tally keeps review history for undo and deletes it with the batch. API responses use `Cache-Control: no-store`.

If you put Tally behind another host name, list it in `TALLY_ALLOWED_HOSTS`, set `TALLY_ACCESS_TOKEN`, and share the token only with the approved reviewer. All access uses the same token.

## Deletion checklist

1. Export only to the organization-approved destination, if an export is needed.
2. Delete the form or batch in Tally and keep the deletion receipt.
3. Confirm the source image is gone from the local data folder.
4. Delete downloaded exports and any backups or copies made outside Tally.
5. Record who approved deletion and when.

Deletion removes data managed by this Tally process. Deleted database rows are overwritten. It cannot erase a file that was copied elsewhere, and it does not prove that an operating-system backup has expired.

[Export format](EXPORT.md)
