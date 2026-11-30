#!/usr/bin/env sh
set -e
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PY="${PYTHON:-python3}"
"$PY" -m pip install --disable-pip-version-check -r "$ROOT/requirements.txt" pyinstaller
"$PY" "$ROOT/scripts/build_backend.py" "$@"
echo "[build] backend ready: $ROOT/dist/signal-forge-backend/"
echo "[build] next: cd electron && npm install && npm run dist"
