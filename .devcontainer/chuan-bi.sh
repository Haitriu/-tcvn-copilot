#!/usr/bin/env bash
# Chạy một lần khi tạo máy: cài uv và tải sẵn thư viện để lần mở đầu nhanh hơn. uv tự tải Python 3.12.
set -euo pipefail
cd "$(dirname "$(realpath "$0")")/.."
if ! command -v uv > /dev/null; then
    curl -fsSL --retry 3 "https://github.com/astral-sh/uv/releases/download/0.11.32/uv-$(uname -m)-unknown-linux-gnu.tar.gz" \
        | sudo tar -xz -C /usr/local/bin --strip-components=1
fi
uv sync --frozen --quiet --python 3.12
(cd frontend && npm ci --no-audit --no-fund --silent)
