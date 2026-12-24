#!/usr/bin/env bash
# Start the local Tally workspace, or prepare its Python environment only.

set -euo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"
VENV_DIR="$ROOT_DIR/.venv"
SETUP_ONLY=0

usage() {
    cat <<'EOF'
Usage: ./dev.sh [--setup-only]

Start the local Tally workspace. The first run creates .venv and installs the
Python dependencies. Use --setup-only to prepare the Python environment
without starting the server.

Set PORT to change the local server port, for example: PORT=8010 ./dev.sh
EOF
}

if [[ "$#" -gt 1 ]]; then
    usage >&2
    exit 2
fi

case "${1:-}" in
    "") ;;
    --setup-only) SETUP_ONLY=1 ;;
    --help|-h) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
esac

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

log() { echo -e "${GREEN}==>${NC} $1"; }
warn() { echo -e "${YELLOW}Warning:${NC} $1"; }
error() { echo -e "${RED}Error:${NC} $1"; exit 1; }

# Check Python version
if ! command -v python3 &>/dev/null; then
    if [[ "$OSTYPE" == "darwin"* ]]; then
        error "python3 not found. Install Python 3.12+ with: brew install python@3.12 (or download it from https://www.python.org/downloads/)."
    else
        error "python3 not found. Install Python 3.12+ with: sudo apt-get install python3 python3-venv"
    fi
fi

if ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)'; then
    PYTHON_VERSION=$(python3 -c 'import sys; print(".".join(map(str, sys.version_info[:2])))')
    error "Python 3.12+ required (found $PYTHON_VERSION)"
fi

# Check Tesseract
if ! command -v tesseract &>/dev/null; then
    warn "Tesseract not found"
    if [[ "$OSTYPE" == "darwin"* ]]; then
        log "Install with: brew install tesseract"
    else
        log "Install with: sudo apt-get install tesseract-ocr"
    fi
    warn "Tally can run without Tesseract. It is an optional fallback for text recognition."
fi

# Setup venv if needed
if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    log "Creating virtual environment..."
    if ! python3 -m venv "$VENV_DIR"; then
        error "Could not create Python virtual environment. On Ubuntu or Debian, install python3-venv with: sudo apt-get install python3-venv"
    fi
fi

# Check bundled handwriting model
if [[ ! -f "$ROOT_DIR/eval/models/handwriting.onnx" ]]; then
    warn "Handwriting model file eval/models/handwriting.onnx is missing. Tally will fall back to Apple Vision or Tesseract when available."
fi

# Install Python deps
log "Installing Python dependencies..."
"$VENV_DIR/bin/python" -m pip install -q -r requirements.txt

# On macOS, build the Apple Vision helper so handwriting is read by the system's
# own recognizer. Without it, Tally uses the bundled model and optional Tesseract.
VISION_HELPER="$VENV_DIR/bin/tally-vision-helper"
if [[ "$OSTYPE" == "darwin"* ]]; then
    if [[ ! -x "$VISION_HELPER" || eval/vision_helper.swift -nt "$VISION_HELPER" ]]; then
        if xcrun --find swiftc &>/dev/null; then
            log "Building the Apple Vision helper..."
            if ! xcrun swiftc -O eval/vision_helper.swift -o "$VISION_HELPER" 2>/dev/null; then
                warn "The Apple Vision helper did not build. Check names and free text closely."
            fi
        else
            warn "Swift compiler not found. To enable Apple Vision, run xcode-select --install."
        fi
    fi
fi

log ""
if [[ "$SETUP_ONLY" -eq 1 ]]; then
    log "Setup complete. Start Tally with: ./dev.sh"
    exit 0
fi

# Load .env when present without overriding explicit environment variables.
if [[ -f "$ROOT_DIR/.env" ]]; then
    while IFS= read -r line || [[ -n "$line" ]]; do
        [[ -z "$line" || "$line" =~ ^[[:space:]]*# ]] && continue
        if [[ "$line" =~ ^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]]; then
            env_key="${BASH_REMATCH[2]}"
            env_val="${BASH_REMATCH[3]}"
            env_val="${env_val%$'\r'}"
            if [[ "$env_val" =~ ^\"(.*)\"$ ]]; then
                env_val="${BASH_REMATCH[1]}"
            elif [[ "$env_val" =~ ^\'(.*)\'$ ]]; then
                env_val="${BASH_REMATCH[1]}"
            fi
            if [[ -z "${!env_key+x}" ]]; then
                export "$env_key=$env_val"
            fi
        fi
    done < "$ROOT_DIR/.env"
fi

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8000}"

if [[ ! -f "$ROOT_DIR/frontend/out/app.html" || ! -f "$ROOT_DIR/frontend/out/index.html" || ! -d "$ROOT_DIR/frontend/out/_next/static" ]]; then
    error "Browser files are missing. Install Node.js 20.9+, run (cd frontend && npm ci && npm run build), then run ./dev.sh again. See README.md."
fi

if ! env HOST="$HOST" PORT="$PORT" "$VENV_DIR/bin/python" -c 'import os, socket; s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind((os.environ["HOST"], int(os.environ["PORT"]))); s.close()' 2>/dev/null; then
    error "Port ${PORT} is already in use. Close the other program or run: PORT=8010 ./dev.sh"
fi

log "Setup complete. Starting Tally at http://localhost:${PORT}/app"
log "Press Ctrl+C to stop the local server."
exec "$VENV_DIR/bin/python" -m uvicorn backend.app:app --host "$HOST" --port "$PORT"
