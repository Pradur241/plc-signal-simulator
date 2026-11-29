#!/usr/bin/env sh
set -e
ELECTRON_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/../electron" && pwd)
cd "$ELECTRON_DIR"
npm install
npm run dist
echo "[build] installers ready: $ELECTRON_DIR/../dist-electron/"
