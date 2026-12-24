"""The no-developer-tools ZIP holds what the server needs and nothing private."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from tools import build_release

ROOT = Path(__file__).resolve().parents[1]
LOCAL_PACKAGES = {"backend", "eval", "tools"}


@pytest.fixture(scope="module")
def release(tmp_path_factory):
    """Build from the repo, with a stand-in frontend if this checkout has no built one."""
    work = tmp_path_factory.mktemp("release")
    root = ROOT
    if not (ROOT / "frontend/out/app.html").is_file():
        root = work / "source"
        for folder in ("backend", "eval", "samples", "tools/synth", "packaging", "frontend/app/fonts", "frontend/lib"):
            shutil.copytree(ROOT / folder, root / folder)
        for name in ("requirements.txt", "LICENSE", "THIRD_PARTY_NOTICES.md"):
            shutil.copy(ROOT / name, root / name)
        (root / "frontend/out/_next/static").mkdir(parents=True)
        for page in ("index.html", "app.html", "_next/static/app.js"):
            (root / "frontend/out" / page).write_text("stand-in", encoding="utf-8")
    archive = build_release.build(root, work / "dist", allow_stale=True, vision_helper=False)
    with zipfile.ZipFile(archive) as zipped:
        zipped.extractall(work / "unpacked folder")
        infos = zipped.infolist()
    top = f"Tally-{build_release.read_version()}"
    assert all(info.filename.startswith(f"{top}/") for info in infos)
    names = {info.filename.removeprefix(f"{top}/"): info for info in infos}
    return names, work / "unpacked folder" / top


def test_required_files_are_present(release):
    names, _ = release
    required = {
        "Start Tally.command",
        "Start Tally.bat",
        "start-tally.ps1",
        "READ ME FIRST.txt",
        "requirements.txt",
        "LICENSE",
        "THIRD_PARTY_NOTICES.md",
        "backend/app.py",
        "eval/layouts.py",
        "eval/models/handwriting.onnx",
        "eval/models/confidence.json",
        "eval/models/blanks/pantry_intake.png",
        "samples/manifest.json",
        "tools/synth/templates.py",
        "tools/synth/fonts/DejaVuSansMono.ttf",
        "licenses/fonts/dm-sans-OFL.txt",
        "licenses/fonts/jetbrains-mono-OFL.txt",
        "frontend/out/index.html",
        "frontend/out/app.html",
    }
    assert required - set(names) == set()


def test_private_and_development_paths_are_absent(release):
    names, _ = release
    banned = {".git", ".venv", ".tally-data", "outreach", "node_modules", "__pycache__", "tests", "research", "docs"}
    for name in names:
        parts = set(name.split("/"))
        assert not parts & banned, name
        assert not any(part.startswith(".env") or part == ".DS_Store" for part in parts), name


def test_mac_launcher_is_executable_and_windows_files_use_crlf(release):
    names, folder = release
    assert names["Start Tally.command"].external_attr >> 16 & 0o111 == 0o111
    assert b"\r" not in (folder / "Start Tally.command").read_bytes()
    for name in ("Start Tally.bat", "start-tally.ps1"):
        data = (folder / name).read_bytes()
        assert data.count(b"\n") == data.count(b"\r\n")
        assert data.isascii(), "Windows PowerShell misreads other characters without a byte order mark"


def test_read_me_stays_short():
    assert len((ROOT / "packaging/READ ME FIRST.txt").read_text(encoding="utf-8").split()) < 200


def _module_file(folder: Path, module: str) -> Path | None:
    base = folder.joinpath(*module.split("."))
    for path in (base.with_suffix(".py"), base / "__init__.py"):
        if path.is_file():
            return path
    return None


def _imports(tree: ast.AST):
    """Every import statement, except the fallbacks under `except ImportError`."""
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, ast.ExceptHandler) and getattr(node.type, "id", "") == "ImportError":
            continue
        if isinstance(node, ast.Import | ast.ImportFrom):
            yield node
        yield from _imports(node)


def test_every_server_import_resolves(release):
    """Follow imports from backend.app, including the ones inside functions."""
    _, folder = release
    queue, seen, missing = ["backend.app"], set(), []
    while queue:
        module = queue.pop()
        if module in seen:
            continue
        seen.add(module)
        path = _module_file(folder, module)
        if path is None:
            # A folder without __init__.py is still a package.
            if not folder.joinpath(*module.split(".")).is_dir():
                missing.append(module)
            continue
        for node in _imports(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                targets = [alias.name for alias in node.names]
            else:
                base = node.module or ""
                if node.level:  # from .x import y
                    base = ".".join([*module.split(".")[: -node.level], *([base] if base else [])])
                targets = [base]
                if base.split(".")[0] in LOCAL_PACKAGES:
                    submodules = [f"{base}.{alias.name}" for alias in node.names]
                    targets += [name for name in submodules if _module_file(ROOT, name)]
            for target in targets:
                first = target.split(".")[0]
                if first in LOCAL_PACKAGES:
                    queue.append(target)
                elif first not in sys.stdlib_module_names and importlib.util.find_spec(first) is None:
                    missing.append(target)
    assert missing == []


def test_server_imports_from_the_unpacked_folder(release, tmp_path):
    _, folder = release
    code = (
        "import json, sys; sys.path.insert(0, '.'); import backend.app; "
        "print(json.dumps({n: m.__file__ for n, m in list(sys.modules.items()) "
        "if n.split('.')[0] in ('backend', 'eval', 'tools') and getattr(m, '__file__', None)}))"
    )
    env = {**os.environ, "TALLY_DATA_DIR": str(tmp_path), "TALLY_VISION_COMMAND": "off"}
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", code], cwd=folder, env=env, capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout.splitlines()[-1])
    assert loaded
    outside = {name: path for name, path in loaded.items() if not Path(path).is_relative_to(folder.resolve())}
    assert outside == {}


def test_missing_or_old_frontend_is_reported(tmp_path):
    assert "missing" in build_release.frontend_problem(tmp_path)
    out = tmp_path / "frontend/out"
    (out / "_next/static").mkdir(parents=True)
    for page in ("index.html", "app.html"):
        (out / page).write_text("built", encoding="utf-8")
        os.utime(out / page, (1_000_000, 1_000_000))
    source = tmp_path / "frontend/app/page.tsx"
    source.parent.mkdir(parents=True)
    source.write_text("newer", encoding="utf-8")
    assert "older than frontend/app/page.tsx" in build_release.frontend_problem(tmp_path)
