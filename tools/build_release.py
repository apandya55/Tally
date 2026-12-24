"""Build dist/Tally-<version>.zip, the download for people without developer tools.

Only the files listed here go into the ZIP. Run after building the frontend:

    python tools/build_release.py
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# (folder, patterns, where it goes in the ZIP). Patterns are relative to the folder.
CONTENTS = [
    (".", ["requirements.txt", "LICENSE", "THIRD_PARTY_NOTICES.md"], "."),
    ("backend", ["*.py"], "backend"),
    ("eval", ["*.py", "vision_helper.swift", "models/*.onnx", "models/*.json", "models/blanks/*.png"], "eval"),
    ("samples", ["quick_test*", "practice_*", "manifest.json"], "samples"),
    ("tools/synth", ["*.py", "fonts/*"], "tools/synth"),
    ("frontend/app/fonts", ["*-OFL.txt"], "licenses/fonts"),
    ("frontend/out", ["**/*"], "frontend/out"),
]
# Launchers and instructions sit at the top level. Windows files get CRLF endings.
PACKAGING = {
    "Start Tally.command": b"\n",
    "Start Tally.bat": b"\r\n",
    "start-tally.ps1": b"\r\n",
    "READ ME FIRST.txt": b"\r\n",
}
EXECUTABLE = {"Start Tally.command", "bin/tally-vision-helper"}
# Anything the frontend build reads. A newer file here means frontend/out is old.
FRONTEND_SOURCES = [
    "app",
    "components",
    "lib",
    "styles",
    "public",
    "next.config.js",
    "package.json",
    "package-lock.json",
    "postcss.config.js",
    "tailwind.config.ts",
    "tsconfig.json",
]
# Oldest macOS that has wheels for the pinned packages.
MACOS_TARGET = "13.0"


def read_version(root: Path = ROOT) -> str:
    text = (root / "frontend/lib/site.ts").read_text(encoding="utf-8")
    match = re.search(r"APP_VERSION\s*=\s*['\"]([0-9A-Za-z.+-]+)['\"]", text)
    if not match:
        raise SystemExit("Could not find APP_VERSION in frontend/lib/site.ts.")
    return match.group(1)


def frontend_problem(root: Path = ROOT) -> str | None:
    """Why frontend/out cannot be shipped, or None."""
    frontend = root / "frontend"
    out = frontend / "out"
    pages = [out / "index.html", out / "app.html"]
    if not all(page.is_file() for page in pages) or not (out / "_next/static").is_dir():
        return "frontend/out is missing or incomplete. Run: cd frontend && npm ci && npm run build"
    built = min(page.stat().st_mtime for page in pages)
    for name in FRONTEND_SOURCES:
        source = frontend / name
        for path in source.rglob("*") if source.is_dir() else [source]:
            # public/_next and public/*.html are copies of an earlier build.
            relative = path.relative_to(frontend).as_posix()
            if relative.startswith("public/_next/") or (relative.startswith("public/") and path.suffix == ".html"):
                continue
            if path.is_file() and path.name != ".DS_Store" and path.stat().st_mtime > built:
                return f"frontend/out is older than frontend/{relative}. Run: cd frontend && npm run build"
    return None


def release_files(root: Path = ROOT) -> dict[str, Path]:
    """Map of path inside the ZIP to the file it comes from."""
    files: dict[str, Path] = {}
    for folder, patterns, target in CONTENTS:
        base = root / folder
        for pattern in patterns:
            matches = [p for p in sorted(base.glob(pattern)) if p.is_file() and not p.is_symlink()]
            matches = [p for p in matches if p.name != ".DS_Store" and "__pycache__" not in p.parts]
            if not matches:
                raise SystemExit(f"Nothing matches {folder}/{pattern}; the release would be incomplete.")
            for path in matches:
                files[(Path(target) / path.relative_to(base)).as_posix()] = path
    return files


def build_vision_helper(work: Path, root: Path = ROOT) -> Path | None:
    """A universal Apple Vision helper, or None if this computer cannot build one."""
    if sys.platform != "darwin" or not shutil.which("xcrun"):
        return None
    if subprocess.run(["xcrun", "--find", "swiftc"], capture_output=True).returncode != 0:
        return None
    slices = []
    for arch in ("arm64", "x86_64"):
        output = work / f"helper-{arch}"
        target = f"{arch}-apple-macos{MACOS_TARGET}"
        source = str(root / "eval/vision_helper.swift")
        subprocess.run(["xcrun", "swiftc", "-O", "-target", target, source, "-o", str(output)], check=True)
        slices.append(str(output))
    universal = work / "tally-vision-helper"
    subprocess.run(["xcrun", "lipo", "-create", *slices, "-output", str(universal)], check=True)
    subprocess.run(["codesign", "--force", "--sign", "-", str(universal)], check=True)
    return universal


def _add(archive: zipfile.ZipFile, name: str, data: bytes, modified: float, executable: bool) -> None:
    info = zipfile.ZipInfo(name, date_time=time.localtime(modified)[:6])
    info.create_system = 3  # Unix, so unzip tools keep the permissions below.
    info.external_attr = (0o100755 if executable else 0o100644) << 16
    info.compress_type = zipfile.ZIP_DEFLATED
    archive.writestr(info, data)


def build(
    root: Path = ROOT, dist: Path | None = None, *, allow_stale: bool = False, vision_helper: bool = True
) -> Path:
    problem = frontend_problem(root)
    if problem:
        if not (allow_stale and "older than" in problem):
            raise SystemExit(problem)
        print(f"Warning: {problem}")

    version = read_version(root)
    top = f"Tally-{version}"
    dist = dist or root / "dist"
    dist.mkdir(parents=True, exist_ok=True)
    output = dist / f"{top}.zip"
    partial = output.with_suffix(".zip.part")

    with tempfile.TemporaryDirectory() as work:
        files = release_files(root)
        if vision_helper:
            helper = build_vision_helper(Path(work), root)
            if helper:
                files["bin/tally-vision-helper"] = helper
            else:
                print("Warning: no Swift compiler here, so this release has no Apple Vision helper.")
        with zipfile.ZipFile(partial, "w") as archive:
            for name, path in files.items():
                _add(archive, f"{top}/{name}", path.read_bytes(), path.stat().st_mtime, name in EXECUTABLE)
            for name, newline in PACKAGING.items():
                path = root / "packaging" / name
                data = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", newline)
                _add(archive, f"{top}/{name}", data, path.stat().st_mtime, name in EXECUTABLE)
    partial.replace(output)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--allow-stale", action="store_true", help="ship frontend/out even if the source is newer")
    args = parser.parse_args()
    output = build(allow_stale=args.allow_stale)
    print(f"Built {output} ({output.stat().st_size / 1_000_000:.1f} MB)")


if __name__ == "__main__":
    main()
