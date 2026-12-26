#!/usr/bin/env bash
# Nạp văn bản pháp luật chính thức vào bản chạy thử. Cần mạng. Chạy bat-drawing.sh ít nhất một lần trước đó.
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
umask 077
export PYTHONPATH="$PWD/backend" ENV=dev EMBEDDER=auto
export DATA_DIR="$PWD/data/drawing-demo" UPLOAD_DIR="$PWD/data/drawing-demo/uploads"
export DATABASE_URL="sqlite:///$DATA_DIR/demo.db"
[[ -e "$DATA_DIR/initialized" ]] || { echo "Hãy chạy bash bat-drawing.sh một lần trước."; exit 1; }
exec .venv/bin/python -m app.ingest.official "$@"
