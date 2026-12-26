"""Where a workspace keeps its data: folders, the encryption key, the database, and memory-only batches."""

from __future__ import annotations

import base64
import logging
import os
import shutil
import sqlite3
import tempfile
import threading
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.pages import PAGES

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("TALLY_DATA_DIR", ROOT / ".tally-data"))
UPLOAD_DIR = DATA_DIR / "uploads"
TEMP_DIR = DATA_DIR / "tmp"
DB_PATH = DATA_DIR / "tally.sqlite3"
KEY_PATH = DATA_DIR / ".key"
logger = logging.getLogger("tally")
DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
TEMP_DIR.mkdir(parents=True, exist_ok=True)
tempfile.tempdir = str(TEMP_DIR)
try:
    os.chmod(DATA_DIR, 0o700)
    os.chmod(UPLOAD_DIR, 0o700)
    os.chmod(TEMP_DIR, 0o700)
except OSError:
    pass


class KeyRecoveryError(RuntimeError):
    """Raised when retained encrypted values cannot be decrypted with the local key."""


_CIPHER_LOCK = threading.RLock()
_CIPHER_KEY_BYTES: bytes | None = None
CIPHER = None
_checked: tuple[str, Any, str] | None = None  # the workspace and key that were last found to match
VOLATILE: dict[str, dict[str, Any]] = {}
VOLATILE_IMAGES: dict[str, bytes] = {}
VOLATILE_IMAGE_TYPES: dict[str, str] = {}
VOLATILE_HISTORY: dict[str, list[dict[str, Any]]] = {}
VOLATILE_LOCKS: dict[str, dict[str, Any]] = {}
volatile_lock = threading.RLock()


def _is_fernet_token(value: str | None) -> bool:
    if not value:
        return False
    if value.startswith("gAAAAA"):
        return True
    if len(value) < 100 or not value.startswith("gA"):
        return False
    try:
        raw = base64.urlsafe_b64decode(value.encode("ascii"))
    except Exception:
        return False
    return len(raw) >= 73 and raw[0] == 0x80 and (len(raw) - 57) % 16 == 0


KEY_CHECK_NAME = "workspace_key_check"
_KEY_CHECK_VALUE = "tally-workspace-key-v1"


def has_encrypted_rows(conn: sqlite3.Connection | None = None) -> bool:
    if conn is None and not DB_PATH.exists():
        return False
    try:
        if conn is not None:
            row = conn.execute("SELECT value FROM workspace_meta WHERE key = ?", (KEY_CHECK_NAME,)).fetchone()
            if row and _is_fernet_token(row["value"]):
                return True
            for table in ("fields", "field_history"):
                for row in conn.execute(
                    f"SELECT extracted_enc, normalized FROM {table} WHERE extracted_enc != '' OR normalized != ''"
                ):
                    if _is_fernet_token(row["extracted_enc"]) or _is_fernet_token(row["normalized"]):
                        return True
            return False
        with db() as own_conn:
            return has_encrypted_rows(own_conn)
    except sqlite3.Error as exc:
        raise KeyRecoveryError("Could not verify workspace encryption state; retry when the database is available.") from exc


def workspace_cipher_error(
    cipher,
    *,
    conn: sqlite3.Connection | None = None,
    backfill: bool = False,
) -> str | None:
    """Ensure the active Fernet cipher matches any existing encrypted workspace state."""
    global _checked
    if cipher is None:
        return "Encrypted storage is unavailable. Choose memory-only mode or repair the local encryption key before uploading."
    if conn is None and not DB_PATH.exists():
        return None
    try:
        if conn is None:
            with db() as own_conn:
                return workspace_cipher_error(cipher, conn=own_conn, backfill=backfill)
        check_row = conn.execute("SELECT value FROM workspace_meta WHERE key = ?", (KEY_CHECK_NAME,)).fetchone()
        # Every saved value comes through here. Once this key has opened this workspace's
        # check value, only a different key or a different workspace needs a new look.
        proof = (str(DB_PATH), cipher, check_row["value"]) if check_row else None
        if proof and proof == _checked:
            return None
        tokens: list[str] = []
        if check_row and _is_fernet_token(check_row["value"]):
            tokens.append(check_row["value"])
        for table in ("fields", "field_history"):
            for row in conn.execute(
                f"SELECT extracted_enc, normalized FROM {table} WHERE extracted_enc != '' OR normalized != ''"
            ):
                for col in ("extracted_enc", "normalized"):
                    val = row[col]
                    if _is_fernet_token(val):
                        tokens.append(val)
                        break
                if len(tokens) >= 8:
                    break
        for token in tokens:
            try:
                cipher.decrypt(token.encode())
            except Exception:
                return (
                    "The current local encryption key does not match existing retained batches in this workspace. "
                    "Restore the original .key file or delete existing batches before uploading."
                )
        if proof:
            _checked = proof
        if backfill and not check_row:
            has_batches = conn.execute("SELECT 1 FROM batches LIMIT 1").fetchone() is not None
            if tokens or has_batches:
                record_workspace_key_check(cipher, conn=conn)
    except sqlite3.Error as exc:
        raise KeyRecoveryError("Could not verify workspace encryption state; retry when the database is available.") from exc
    return None


def record_workspace_key_check(cipher, *, conn: sqlite3.Connection | None = None) -> None:
    if conn is None:
        with db() as own_conn:
            record_workspace_key_check(cipher, conn=own_conn)
        return
    existing = conn.execute("SELECT 1 FROM workspace_meta WHERE key = ?", (KEY_CHECK_NAME,)).fetchone()
    if not existing:
        conn.execute(
            "INSERT OR REPLACE INTO workspace_meta (key, value) VALUES (?, ?)",
            (KEY_CHECK_NAME, cipher.encrypt(_KEY_CHECK_VALUE.encode()).decode()),
        )


def open_cipher(*, create: bool = False):
    """Load the local encryption key, creating it only when retained data is written."""
    global CIPHER, _CIPHER_KEY_BYTES
    with _CIPHER_LOCK:
        try:
            from cryptography.fernet import Fernet

            if not KEY_PATH.exists():
                if _CIPHER_KEY_BYTES is not None:
                    CIPHER = None
                    _CIPHER_KEY_BYTES = None
                elif CIPHER is not None:
                    return CIPHER
                if not create or has_encrypted_rows():
                    return None
                key_bytes = Fernet.generate_key()
                KEY_PATH.write_bytes(key_bytes)
                try:
                    os.chmod(KEY_PATH, 0o600)
                except OSError:
                    pass
                CIPHER = Fernet(key_bytes)
                _CIPHER_KEY_BYTES = key_bytes
                return CIPHER
            key_bytes = KEY_PATH.read_bytes()
            if key_bytes == _CIPHER_KEY_BYTES and CIPHER is not None:
                return CIPHER
            fernet = Fernet(key_bytes)
            CIPHER = fernet
            _CIPHER_KEY_BYTES = key_bytes
            return fernet
        except KeyRecoveryError:
            raise
        except Exception:
            CIPHER = None
            _CIPHER_KEY_BYTES = None
            return None


def enc(value: str, *, conn: sqlite3.Connection | None = None) -> str:
    cipher = open_cipher(create=True)
    mismatch = workspace_cipher_error(cipher, conn=conn, backfill=True)
    if mismatch:
        raise KeyRecoveryError(mismatch)
    return cipher.encrypt(value.encode()).decode()


def dec(value: str | None, cipher=None) -> str:
    """Decrypt one value. Pass the cipher when reading many, so the key file is opened once."""
    if not value:
        return ""
    if value.startswith("plain:"):
        return value[6:]
    if not _is_fernet_token(value):
        return value
    cipher = cipher or open_cipher()
    if cipher is None:
        raise KeyRecoveryError(
            "Local encryption key is missing or unreadable. Restore the original .key file to recover retained values."
        )
    try:
        return cipher.decrypt(value.encode()).decode()
    except Exception as exc:
        raise KeyRecoveryError(
            "Retained values could not be decrypted with the current local key. Restore the original .key file."
        ) from exc


@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA secure_delete = ON")  # deleted rows are overwritten, not left in free pages
        conn.execute("PRAGMA busy_timeout = 30000")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with db() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS batches (
                id TEXT PRIMARY KEY, created_at TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', template_id TEXT NOT NULL,
                retention TEXT NOT NULL, status TEXT NOT NULL, total_forms INTEGER NOT NULL,
                reviewed_fields INTEGER NOT NULL DEFAULT 0,
                processed_forms INTEGER NOT NULL DEFAULT 0, last_field_id TEXT
            );
            CREATE TABLE IF NOT EXISTS forms (
                id TEXT PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
                filename TEXT NOT NULL, image_path TEXT, quality TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'ready'
            );
            CREATE TABLE IF NOT EXISTS fields (
                id TEXT PRIMARY KEY, form_id TEXT NOT NULL REFERENCES forms(id) ON DELETE CASCADE,
                field_id TEXT NOT NULL, label TEXT NOT NULL, field_type TEXT NOT NULL,
                bbox TEXT NOT NULL, extracted_enc TEXT NOT NULL DEFAULT '',
                normalized TEXT NOT NULL DEFAULT '', confidence REAL NOT NULL DEFAULT 0,
                flagged INTEGER NOT NULL DEFAULT 1, status TEXT NOT NULL DEFAULT 'pending',
                reviewed_at TEXT, reviewer TEXT NOT NULL DEFAULT 'local-user',
                tier TEXT NOT NULL DEFAULT 'check',
                UNIQUE(form_id, field_id)
            );
            CREATE TABLE IF NOT EXISTS field_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                field_id TEXT NOT NULL,
                extracted_enc TEXT NOT NULL,
                normalized TEXT NOT NULL,
                status TEXT NOT NULL,
                reviewed_at TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS field_locks (
                field_id TEXT PRIMARY KEY, token TEXT NOT NULL, reviewer TEXT NOT NULL,
                expires_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS workspace_meta (
                key TEXT PRIMARY KEY, value TEXT NOT NULL
            );
            """
        )
        columns = {row[1] for row in conn.execute("PRAGMA table_info(batches)")}
        if "name" not in columns:
            conn.execute("ALTER TABLE batches ADD COLUMN name TEXT NOT NULL DEFAULT ''")
        if "processed_forms" not in columns:
            conn.execute("ALTER TABLE batches ADD COLUMN processed_forms INTEGER NOT NULL DEFAULT 0")
        if "last_field_id" not in columns:
            conn.execute("ALTER TABLE batches ADD COLUMN last_field_id TEXT")
        # These review budget/audit bits arent used now. Keep undo history though.
        for legacy_column in ("review_share", "spotcheck_ids"):
            if legacy_column in columns:
                conn.execute(f"ALTER TABLE batches DROP COLUMN {legacy_column}")
        if "tier" not in {row[1] for row in conn.execute("PRAGMA table_info(fields)")}:
            # Old model scores arent calibrated, so these fields still get checked one by one.
            conn.execute("ALTER TABLE fields ADD COLUMN tier TEXT NOT NULL DEFAULT 'check'")
        # What a repeated answer is, other readings, and a reading that a repeated answer replaced
        # are all people's data, so they are stored encrypted like the values.
        if "repeats_enc" not in columns:
            conn.execute("ALTER TABLE batches ADD COLUMN repeats_enc TEXT NOT NULL DEFAULT ''")
        field_columns = {row[1] for row in conn.execute("PRAGMA table_info(fields)")}
        for name in ("options_enc", "reading_enc"):
            if name not in field_columns:
                conn.execute(f"ALTER TABLE fields ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")
        if "group_id" not in {row[1] for row in conn.execute("PRAGMA table_info(field_history)")}:
            conn.execute("ALTER TABLE field_history ADD COLUMN group_id TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS history_by_field ON field_history(field_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS forms_by_batch ON forms(batch_id)")
        conn.execute("UPDATE fields SET flagged = 1 WHERE status = 'pending'")
        conn.execute("DROP TABLE IF EXISTS audit")


init_db()


def now() -> str:
    return datetime.now(UTC).isoformat()


def volatile_form(form_id: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """The memory-only batch and form with this id. Call it while holding volatile_lock."""
    for batch in VOLATILE.values():
        for form in batch["forms"]:
            if form["id"] == form_id:
                return batch, form
    return None


UNREAD = ("queued", "processing")


def count_progress(conn: sqlite3.Connection, batch_id: str) -> bool:
    """Bring a batch's counts up to date, and open it for export once every form is read.

    The counts come from the forms themselves, so it does not matter which form finished
    first or whether one was deleted while it was being read.
    """
    total, unread = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(status IN (?, ?)), 0) FROM forms WHERE batch_id = ?", (*UNREAD, batch_id)
    ).fetchone()
    conn.execute(
        "UPDATE batches SET total_forms = ?, processed_forms = ?, status = ? WHERE id = ?",
        (total, total - unread, "processing" if unread else "review", batch_id),
    )
    return not unread


def count_volatile_progress(batch: dict[str, Any]) -> None:
    unread = sum(form["status"] in UNREAD for form in batch["forms"])
    batch["total_forms"] = len(batch["forms"])
    batch["processed_forms"] = len(batch["forms"]) - unread
    batch["status"] = "processing" if unread else "review"


_cleanup_lock = threading.Lock()


def remove_batch_files(batch_id: str, form_paths: list[tuple[str, str]]) -> tuple[list[str], list[str]]:
    """Unlink retained form images and remove the batch upload folder, tracking failures."""
    PAGES.drop(form_id for form_id, _ in form_paths)  # no copy outlives the scan
    removed_form_ids: list[str] = []
    failed_paths: list[str] = []
    for form_id, image_path in form_paths:
        path = Path(image_path)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        if path.exists():
            failed_paths.append(str(path))
        else:
            removed_form_ids.append(form_id)
    batch_dir = UPLOAD_DIR / batch_id
    if batch_dir.exists() and not failed_paths:
        try:
            shutil.rmtree(batch_dir)
        except OSError:
            pass
    if batch_dir.exists() and str(batch_dir) not in failed_paths:
        failed_paths.append(str(batch_dir))
    return removed_form_ids, failed_paths


def delete_scans_if_reviewed(batch_id: str) -> str | None:
    """Delete a batch's scans once every form is read and every field is decided."""
    # The last save and the last form to be read can both get here at the same moment.
    with _cleanup_lock:
        return _delete_scans_if_reviewed(batch_id)


def _delete_scans_if_reviewed(batch_id: str) -> str | None:
    with db() as conn:
        batch = conn.execute("SELECT retention, status FROM batches WHERE id = ?", (batch_id,)).fetchone()
        # Later forms have no fields yet while OCR runs, but we still need their scans.
        if not batch or batch["retention"] != "delete_after_review" or batch["status"] != "review":
            return None
        if not conn.execute("SELECT 1 FROM forms WHERE batch_id = ?", (batch_id,)).fetchone():
            return None
        pending = conn.execute(
            "SELECT COUNT(*) AS n FROM fields WHERE form_id IN (SELECT id FROM forms WHERE batch_id = ?) AND status = 'pending'",
            (batch_id,),
        ).fetchone()["n"]
        if pending != 0:
            return None
        rows = conn.execute(
            "SELECT id, image_path FROM forms WHERE batch_id = ? AND image_path IS NOT NULL", (batch_id,)
        ).fetchall()
    removed_ids, failed = remove_batch_files(batch_id, [(row["id"], row["image_path"]) for row in rows])
    if removed_ids:
        with db() as conn:
            placeholders = ",".join("?" for _ in removed_ids)
            conn.execute(f"UPDATE forms SET image_path = NULL WHERE id IN ({placeholders})", removed_ids)
    if failed:
        logger.warning("Automatic post-review cleanup left %s behind for batch %s", ", ".join(failed), batch_id)
        return "Source scans could not be removed automatically; check folder permissions or delete the batch to retry."
    return None
