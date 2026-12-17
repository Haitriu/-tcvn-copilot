#!/usr/bin/env bash
# Run the local checks from a fresh checkout; only lockfile installs use the network.
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

for program in uv node npm; do
  if ! command -v "$program" >/dev/null 2>&1; then
    printf 'Thiếu %s. Cần uv, Python 3.12+ và Node.js 24 kèm npm để chạy bộ kiểm tra.\n' "$program" >&2
    exit 127
  fi
done

uv sync --frozen
PYTHONPATH=backend LLM_PROVIDER=fake EMBEDDER=fake UV_OFFLINE=true uv run --no-sync pytest -q
UV_OFFLINE=true uv run --no-sync ruff check backend
(
  cd "$repo_root/frontend"
  npm ci --no-audit --no-fund
  npm run build
)
