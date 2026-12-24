from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import app as app_mod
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
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp)
    monkeypatch.setattr(app_mod, "UPLOAD_DIR", upload_dir)
    monkeypatch.setattr(app_mod, "TEMP_DIR", temp_dir)
    monkeypatch.setattr(app_mod, "DB_PATH", db_path)
    monkeypatch.setattr(app_mod, "KEY_PATH", key_path)
    monkeypatch.setattr(app_mod, "CIPHER", None)
    monkeypatch.setattr(app_mod, "_CIPHER_KEY_BYTES", None)
    monkeypatch.setattr(layouts, "LAYOUT_DIR", layout_dir)

    with app_mod._volatile_lock:
        app_mod.VOLATILE.clear()
        app_mod.VOLATILE_IMAGES.clear()
        app_mod.VOLATILE_IMAGE_TYPES.clear()
        app_mod.VOLATILE_HISTORY.clear()
        app_mod.VOLATILE_LOCKS.clear()
    with layouts._lock:
        layouts._cache.clear()

    app_mod.init_db()
    client = TestClient(app_mod.app)
    try:
        yield client, tmp
    finally:
        with app_mod._volatile_lock:
            app_mod.VOLATILE.clear()
            app_mod.VOLATILE_IMAGES.clear()
            app_mod.VOLATILE_IMAGE_TYPES.clear()
            app_mod.VOLATILE_HISTORY.clear()
            app_mod.VOLATILE_LOCKS.clear()
        with layouts._lock:
            layouts._cache.clear()
        shutil.rmtree(tmp, ignore_errors=True)
        os.environ.pop("TALLY_DATA_DIR", None)
