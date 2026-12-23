#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

# Không đọc .env của người chạy, không dùng khóa/cơ sở dữ liệu thật.
export POSTGRES_PASSWORD="$(openssl rand -hex 20)"
export JWT_SECRET="$(openssl rand -hex 32)"
export LLM_PROVIDER=fake EMBEDDER=fake ANTHROPIC_API_KEY=
export OPEN_SIGNUP=1 DOMAIN=localhost
export RULES_PATH=/app/data/samples/rules_sample.yaml
project="tcvn-smoke-$(openssl rand -hex 8)"
compose=(docker compose --env-file /dev/null --project-name "$project"
  -f docker-compose.yml -f deploy/compose.https.yml -f deploy/compose.smoke.yml)
"${compose[@]}" config --quiet

cleanup() {
  local status=$?
  trap - EXIT
  if (( status != 0 )); then
    "${compose[@]}" ps --all || true
    "${compose[@]}" logs --no-color --tail 80 || true
  fi
  "${compose[@]}" down --volumes --remove-orphans || {
    if (( status == 0 )); then status=1; fi
  }
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

"${compose[@]}" up --build --wait --wait-timeout 120
"${compose[@]}" exec -T api python - <<'PY'
import json
from urllib.request import urlopen

for url in ("http://127.0.0.1:8000/health", "http://web/api/health"):
    with urlopen(url, timeout=5) as response:
        if response.status != 200 or json.load(response) != {"status": "ok"}:
            raise SystemExit(f"Health check không đạt: {url}")
        print(f"PASS {url}")
PY

"${compose[@]}" exec -T api python - < deploy/smoke_https.py

# Đi hết một lượt thật: đăng nhập, tải bản vẽ mẫu, worker kiểm, đọc vi phạm và mô hình 3D qua nginx.
export SMOKE_PASSWORD="$(openssl rand -hex 16)"
"${compose[@]}" exec -T -e ADMIN_PASSWORD="$SMOKE_PASSWORD" api python -m app.auth.create_admin --username smoke
"${compose[@]}" exec -T -e SMOKE_PASSWORD api python - < deploy/smoke_drawing.py

# Sao lưu, phá dữ liệu, khôi phục, rồi so lại đúng số người dùng và tệp cũ.
count() {
  "${compose[@]}" exec -T backup sh -c 'psql -Atc "select count(*) from users"; cd /data && find . -type f -exec sha256sum {} + | sort | sha256sum'
}
"${compose[@]}" stop api worker
before="$(count)"
name="$("${compose[@]}" exec -T backup sh /sao-luu.sh mot-lan)"
"${compose[@]}" exec -T backup sh -c 'psql -qc "drop table users cascade; create table la (x int)"; rm -rf /data/drawing; echo la > /data/la'
"${compose[@]}" exec -T backup sh /sao-luu.sh khoi-phuc "$name"
[[ "$(count)" == "$before" ]] || { echo "Khôi phục không khớp bản sao lưu"; exit 1; }
"${compose[@]}" exec -T backup rm -rf "/sao-luu/$name"
"${compose[@]}" up --wait --wait-timeout 60 api worker
"${compose[@]}" exec -T api python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health', timeout=5)"
echo "PASS sao lưu và khôi phục"
