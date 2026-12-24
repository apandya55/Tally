#!/bin/bash
# Double-click to start Tally on a Mac. The first run sets up a private Python
# inside this folder; later runs start straight away. Closing the window stops
# Tally. Set TALLY_NO_BROWSER=1 to start without opening a browser.

UV_VERSION="0.14.0"
# From https://github.com/astral-sh/uv/releases/tag/0.14.0
UV_SHA256="9f29a3f22aff771cb5695eb5e3f77e359177e6d09ea0278b0aa3928ec6b63fb1"
UV_NAME="uv-aarch64-apple-darwin"

ROOT="$(cd "$(dirname "$0")" && pwd)" || exit 1
RUNTIME="$ROOT/.runtime"
VENV="$ROOT/.venv"
PYTHON="$VENV/bin/python"
UV="$RUNTIME/uv-$UV_VERSION/uv"
MARKER="$VENV/.tally-installed"
SERVER_PID=""

pause() {
    [ -t 0 ] && read -r -p "Press Return to close this window." _
}

fail() {
    echo
    echo "$1"
    pause
    exit 1
}

# True for a Python that can run Tally's pinned packages on this Mac.
python_ok() {
    "$1" -c 'import platform, sys, venv, ensurepip
sys.exit(0 if (3, 12) <= sys.version_info[:2] <= (3, 14) and platform.machine() == "arm64" else 1)' >/dev/null 2>&1
}

system_python() {
    local name path
    for name in python3.12 python3.13 python3.14 python3; do
        path="$(command -v "$name")" || continue
        # /usr/bin/python3 is too old and can open an installer window.
        case "$path" in /usr/bin/*) continue ;; esac
        if python_ok "$path"; then
            echo "$path"
            return 0
        fi
    done
    return 1
}

get_uv() {
    [ -x "$UV" ] && return 0
    local archive="$RUNTIME/$UV_NAME.tar.gz" sum
    echo "Downloading the setup tool..."
    curl --fail --location --proto '=https' --retry 2 --connect-timeout 20 --progress-bar \
        -o "$archive" "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/$UV_NAME.tar.gz" ||
        fail "Tally could not download what it needs. Connect this computer to the internet, then double-click Start Tally again."
    sum="$(shasum -a 256 "$archive" | cut -d ' ' -f 1)"
    if [ "$sum" != "$UV_SHA256" ]; then
        rm -f "$archive"
        fail "A downloaded file was damaged or changed, so Tally did not use it. Try again, on another network if you can."
    fi
    mkdir -p "$(dirname "$UV")" &&
        tar -xzf "$archive" -C "$(dirname "$UV")" --strip-components 1 ||
        fail "Tally could not unpack the setup tool. Free some disk space, then double-click Start Tally again."
    rm -f "$archive"
}

install_with_system_python() {
    local found
    found="$(system_python)" || return 1
    echo "Using the Python already on this Mac: $found"
    "$found" -m venv --clear "$VENV" &&
        "$PYTHON" -m pip install --disable-pip-version-check --only-binary=:all: -r "$ROOT/requirements.txt"
}

install_with_uv() {
    get_uv
    echo "Setting up a private copy of Python inside the Tally folder..."
    "$UV" venv --clear --managed-python --python 3.12 "$VENV" &&
        "$UV" pip install --python "$PYTHON" --only-binary :all: -r "$ROOT/requirements.txt"
}

# A private Python is linked by full path, so moving the folder breaks the link.
# Relink it without downloading anything.
repair_moved_folder() {
    [ -x "$UV" ] && [ -f "$MARKER" ] && [ -d "$RUNTIME/python" ] || return 1
    "$UV" venv --allow-existing --offline --managed-python --python 3.12 "$VENV" >/dev/null 2>&1 && python_ok "$PYTHON"
}

installed() {
    [ -f "$MARKER" ] && [ "$(cat "$MARKER")" = "$WANTED" ] && python_ok "$PYTHON"
}

stop_server() {
    if [ -n "$SERVER_PID" ] && kill -0 "$SERVER_PID" 2>/dev/null; then
        kill "$SERVER_PID" 2>/dev/null
        local tries=0
        while kill -0 "$SERVER_PID" 2>/dev/null && [ "$tries" -lt 50 ]; do
            sleep 0.1
            tries=$((tries + 1))
        done
        kill -9 "$SERVER_PID" 2>/dev/null
    fi
    rm -f "$RUNTIME/launcher.pid" "$RUNTIME/port"
}

open_browser() {
    [ -n "${TALLY_NO_BROWSER:-}" ] || open "$1"
}

cd "$ROOT" || exit 1
echo "Starting Tally. Keep this window open while you use it."

[ -f requirements.txt ] && [ -f backend/app.py ] && [ -f frontend/out/app.html ] ||
    fail "Some Tally files are missing. Unzip the whole download again, then open Start Tally from the new folder."
[ "$(sw_vers -productVersion | cut -d . -f 1)" -ge 13 ] ||
    fail "Tally needs macOS 13 or newer. Update this Mac in System Settings, or use another computer."
[ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = "1" ] ||
    fail "Tally does not yet run on Intel Macs. Use a Mac with an Apple chip (M1 or newer) or a Windows computer."
mkdir -p "$RUNTIME" 2>/dev/null && [ -w "$RUNTIME" ] ||
    fail "Tally cannot write to this folder. Move the whole Tally folder to your Documents folder and try again."

# A second double-click opens the copy that is already running.
if [ -f "$RUNTIME/launcher.pid" ]; then
    other="$(cat "$RUNTIME/launcher.pid")"
    if ps -p "$other" -o command= 2>/dev/null | grep -q "Start Tally.command"; then
        if [ -f "$RUNTIME/port" ]; then
            open_browser "http://127.0.0.1:$(cat "$RUNTIME/port")/app"
        fi
        echo "Tally is already open in another window. You can close this one."
        exit 0
    fi
fi
echo "$$" >"$RUNTIME/launcher.pid"
rm -f "$RUNTIME/port"
trap stop_server EXIT
trap 'exit 130' INT
trap 'exit 129' HUP
trap 'exit 143' TERM

unset PYTHONPATH PYTHONHOME VIRTUAL_ENV
export PYTHONNOUSERSITE=1 PYTHONUTF8=1
# Keep everything uv downloads inside this folder.
export UV_PYTHON_INSTALL_DIR="$RUNTIME/python" UV_CACHE_DIR="$RUNTIME/cache" UV_NO_CONFIG=1

WANTED="$(shasum -a 256 requirements.txt | cut -d ' ' -f 1)"
if ! installed && ! { repair_moved_folder && installed; }; then
    echo "First start: Tally is setting itself up. This needs the internet and takes a few minutes."
    rm -f "$MARKER"
    if ! install_with_system_python; then
        install_with_uv ||
            fail "Setup did not finish. Check the internet connection and free disk space, then double-click Start Tally again."
    fi
    echo "$WANTED" >"$MARKER"
fi

# The text reader that uses Apple Vision ships ready-built. The person has already
# allowed this download to run, so clear the same download flag from this file.
if [ -f bin/tally-vision-helper ] && ! cmp -s bin/tally-vision-helper "$VENV/bin/tally-vision-helper"; then
    cp bin/tally-vision-helper "$VENV/bin/tally-vision-helper" &&
        chmod +x "$VENV/bin/tally-vision-helper" &&
        { xattr -d com.apple.quarantine "$VENV/bin/tally-vision-helper" 2>/dev/null || true; }
fi

PORT="$("$PYTHON" - <<'PY'
import socket

for port in range(8000, 8100):
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            continue
    with socket.socket() as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            server.bind(("127.0.0.1", port))
        except OSError:
            continue
    print(port)
    break
PY
)"
[ -n "$PORT" ] || fail "Tally could not find a free connection on this computer. Restart the computer and try again."

"$PYTHON" -m uvicorn backend.app:app --app-dir "$ROOT" --host 127.0.0.1 --port "$PORT" --log-level warning &
SERVER_PID=$!

URL="http://127.0.0.1:$PORT"
started=$SECONDS
until curl --noproxy '*' --silent --fail --max-time 2 -o /dev/null "$URL/api/health"; do
    kill -0 "$SERVER_PID" 2>/dev/null ||
        fail "Tally stopped while starting. Restart the computer and try again. If it still fails, send a photo of this window to whoever gave you Tally."
    [ $((SECONDS - started)) -lt 180 ] ||
        fail "Tally took too long to start. Close this window and double-click Start Tally again."
    sleep 0.3
done
echo "$PORT" >"$RUNTIME/port"

echo
echo "Tally is running at $URL/app"
echo "To stop Tally, close this window."
open_browser "$URL/app"
wait "$SERVER_PID"
fail "Tally stopped. Double-click Start Tally to start it again."
