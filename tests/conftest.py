from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import app as app_mod
from backend import storage
from eval import layouts

LOCAL_HEADERS = {"host": "localhost:8000"}


@pytest.fixture()
def isolated_app(monkeypatch):
    """Redirect Tally storage to a clean temporary directory for each test."""
    tmp = Path(tempfile.mkdtemp(prefix="tally_test_"))
    upload_dir = tmp / "uploads"
    temp_dir = tmp / "tmp"
    db_path = tmp / "tally.sqlite3"
    key_path = tmp / ".key"
    layout_dir = tmp / "layouts"
    upload_dir.mkdir(parents=True, exist_ok=True)
    temp_dir.mkdir(parents=True, exist_ok=True)
    layout_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("TALLY_DATA_DIR", str(tmp))
    monkeypatch.setattr(storage, "DATA_DIR", tmp)
    monkeypatch.setattr(storage, "UPLOAD_DIR", upload_dir)
    monkeypatch.setattr(storage, "TEMP_DIR", temp_dir)
    monkeypatch.setattr(storage, "DB_PATH", db_path)
    monkeypatch.setattr(storage, "KEY_PATH", key_path)
    monkeypatch.setattr(storage, "CIPHER", None)
    monkeypatch.setattr(storage, "_CIPHER_KEY_BYTES", None)
    monkeypatch.setattr(layouts, "LAYOUT_DIR", layout_dir)

    with storage.volatile_lock:
        storage.VOLATILE.clear()
        storage.VOLATILE_IMAGES.clear()
        storage.VOLATILE_IMAGE_TYPES.clear()
        storage.VOLATILE_HISTORY.clear()
        storage.VOLATILE_LOCKS.clear()
    with layouts._lock:
        layouts._cache.clear()

    storage.init_db()
    client = TestClient(app_mod.app)
    try:
        yield client, tmp
    finally:
        with storage.volatile_lock:
            storage.VOLATILE.clear()
            storage.VOLATILE_IMAGES.clear()
            storage.VOLATILE_IMAGE_TYPES.clear()
            storage.VOLATILE_HISTORY.clear()
            storage.VOLATILE_LOCKS.clear()
        with layouts._lock:
            layouts._cache.clear()
        shutil.rmtree(tmp, ignore_errors=True)
        os.environ.pop("TALLY_DATA_DIR", None)
