import subprocess
import sys
from pathlib import Path

# Generated practice forms, and the unfilled built-in forms the app reads against.
allowed = {Path("samples"), Path("eval/models/blanks")}
suffixes = {".png", ".jpg", ".jpeg", ".webp", ".heic"}
# Approved branding and demo crops with made-up answers, never real forms.
public_assets = {Path("frontend/public") / name for name in (
    "og.png", "icon-192.png", "icon-512.png", "apple-touch-icon.png",
)}
runtime_dirs = {Path(".tally-data"), Path("uploads"), Path("tmp"), Path("temp")}


def is_runtime(path: Path) -> bool:
    return any(root == path or root in path.parents for root in runtime_dirs)


# Check anything Git could pick up, even untracked files.
# Local dependencies and build copies are ignored anyway.
files = subprocess.check_output(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"])
bad = [
    p
    for p in map(Path, filter(None, files.decode(errors="surrogateescape").split("\0")))
    if p.is_file()
    and p.suffix.lower() in suffixes
    and not allowed & set(p.parents)
    and Path("frontend/public/examples") not in p.parents
    and Path("docs/images") not in p.parents
    and p not in public_assets
    and not is_runtime(p)
]
if bad:
    print("Image files outside the approved folders are blocked:")
    print("\n".join(str(p) for p in bad))
    sys.exit(1)
print("image guard: clean")
