#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

tmp=$(mktemp -d)
pids=()
stop() {
  status=$?
  trap - EXIT
  for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
  for pid in "${pids[@]}"; do wait "$pid" 2>/dev/null || true; done
  if (( status != 0 )); then
    for log in "$tmp"/{api,worker,frontend,api-mo,frontend-mo}.log; do
      if [[ -f "$log" ]]; then printf '\n--- %s ---\n' "$log"; tail -40 "$log"; fi
    done
  fi
  rm -rf "$tmp"
  exit "$status"
}
trap stop EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

export PYTHONPATH="$PWD/backend" UV_OFFLINE=true
export DATABASE_URL="sqlite:///$tmp/app.db" DATA_DIR="$tmp/data" UPLOAD_DIR="$tmp/uploads"
export LLM_PROVIDER=fake EMBEDDER=fake VITE_CESIUM_ION_TOKEN=""
export ADMIN_PASSWORD="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(24))')"
export JWT_SECRET="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(48))')"
export E2E_PASSWORD="$ADMIN_PASSWORD" PLAYWRIGHT="$PWD/e2e/node_modules/playwright"
unset DRAWING_DEM_PATH
# Lệnh giả thay cho Claude Code và Codex, để không dùng tài khoản thật trên máy chạy kiểm tra.
export PERSONAL_AI=1 E2E_AI="$tmp/ai"
mkdir -p "$E2E_AI/bin"
cat > "$E2E_AI/bin/claude" <<'SH'
#!/usr/bin/env bash
signed_in=0; [[ -e "$E2E_AI/da-dang-nhap" ]] && signed_in=1
if [[ "$1" == auth ]]; then
  if (( signed_in )); then echo '{"loggedIn": true, "authMethod": "claude.ai", "subscriptionType": "max"}'; else echo '{"loggedIn": false}'; exit 1; fi
  exit 0
fi
cat > /dev/null
while (( $# )); do [[ "$1" == --model ]] && model="$2"; shift; done
if (( signed_in )); then printf '{"is_error": false, "result": "Xin chào từ %s", "modelUsage": {"%s": {}}}' "$model" "$model"
else echo '{"is_error": true, "result": "Not logged in · Please run /login"}'; exit 1; fi
SH
printf '#!/usr/bin/env bash\necho "Not logged in"; exit 1\n' > "$E2E_AI/bin/codex"
chmod +x "$E2E_AI/bin/"*
export PATH="$E2E_AI/bin:$PATH"

# Fail before writing anything if another service occupies a fixed test port.
.venv/bin/python - <<'PY'
import socket
for port in (8000, 5173, 8001, 5174):
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", port))
PY
.venv/bin/python -m app.auth.create_admin --username admin
unset ADMIN_PASSWORD
.venv/bin/python -m uvicorn app.api.main:app --host 127.0.0.1 --port 8000 > "$tmp/api.log" 2>&1 & pids+=("$!")
.venv/bin/python -m app.jobs.worker > "$tmp/worker.log" 2>&1 & pids+=("$!")
(cd frontend && exec node_modules/.bin/vite --host 127.0.0.1 --port 5173 --strictPort) > "$tmp/frontend.log" 2>&1 & pids+=("$!")

await_http() {
  for _ in {1..60}; do
    if curl --noproxy '*' -fsS --max-time 1 "$1" >/dev/null 2>&1; then return 0; fi
    for pid in "${pids[@]}"; do kill -0 "$pid" 2>/dev/null || return 1; done
    sleep 1
  done
  return 1
}
await_http http://127.0.0.1:8000/health
await_http http://127.0.0.1:5173/
# Mỗi bài một dòng. CI chạy hai nhóm song song; không đặt E2E_GROUP thì chạy tất cả.
out() { echo "${E2E_OUTPUT_DIR:-$tmp}/$1"; }
viewer_tests() {
  node frontend/test-recent.cjs
  E2E_OUT="$(out site-layers)" node docs/drawing/e2e/site-layers.cjs
  for file in tuyen_mau.xml tuyen_mau.dxf; do
    E2E_FILE="$file" E2E_OUT="$(out "${file##*.}")" node docs/drawing/e2e/e2e.cjs
  done
  node docs/drawing/e2e/placement.cjs
  E2E_OUT="$(out clearance)" node docs/drawing/e2e/clearance.cjs
  workspace_tests
  NO_GL=1 workspace_tests
}
workspace_tests() { E2E_OUT="$(out workspace)" node docs/drawing/e2e/workspace.cjs; }
# Máy chủ thứ hai mở đăng ký, có kho dữ liệu riêng.
signup_test() {
  export E2E_ADMIN_PASSWORD="$(openssl rand -hex 12)"
  ENV=dev DATABASE_URL="sqlite:///$tmp/mo.db" DATA_DIR="$tmp/mo" ADMIN_PASSWORD="$E2E_ADMIN_PASSWORD" .venv/bin/python -m app.auth.create_admin --username chu
  (export OPEN_SIGNUP=1 PERSONAL_AI=0 GOOGLE_CLIENT_ID=thu DATA_DIR="$tmp/mo" DATABASE_URL="sqlite:///$tmp/mo.db" UPLOAD_DIR="$tmp/mo/uploads"
   exec .venv/bin/python -m uvicorn app.api.main:app --host 127.0.0.1 --port 8001) > "$tmp/api-mo.log" 2>&1 & pids+=("$!")
  (cd frontend && API_TARGET=http://127.0.0.1:8001 exec node_modules/.bin/vite --host 127.0.0.1 --port 5174 --strictPort) > "$tmp/frontend-mo.log" 2>&1 & pids+=("$!")
  await_http http://127.0.0.1:8001/health
  await_http http://127.0.0.1:5174/
  E2E_BASE_URL=http://127.0.0.1:5174 E2E_OUT="$(out dang-ky)" node docs/drawing/e2e/dang-ky.cjs
}
workflow_tests() {
  signup_test
  E2E_OUT="$(out variants)" node docs/drawing/e2e/variants.cjs
  node docs/drawing/e2e/traffic.cjs
  E2E_OUT="$(out ai-plan)" node docs/drawing/e2e/ai-plan.cjs
  E2E_OUT="$(out brief)" node docs/drawing/e2e/brief.cjs
  E2E_PHONE=1 E2E_OUT="$(out brief)" node docs/drawing/e2e/brief.cjs
  E2E_OUT="$(out flyover)" node docs/drawing/e2e/flyover.cjs
  E2E_OUT="$(out studio)" node docs/drawing/e2e/studio.cjs
  STUDIO_PHONE=1 E2E_OUT="$(out studio)" node docs/drawing/e2e/studio.cjs
  E2E_OUT="$(out pdf)" node docs/drawing/e2e/pdf.cjs
  E2E_OUT="$(out pdf-set)" node docs/drawing/e2e/pdf-set.cjs
  E2E_OUT="$(out photo)" node docs/drawing/e2e/photo.cjs
  E2E_OUT="$(out dxf)" node docs/drawing/e2e/dxf.cjs
  E2E_OUT="$(out report)" node docs/drawing/e2e/report.cjs
  .venv/bin/python docs/drawing/e2e/make_ifc_sample.py "$tmp/ifc"
  E2E_IFC="$tmp/ifc" E2E_OUT="$(out ifc)" node docs/drawing/e2e/ifc.cjs
  E2E_OUT="$(out khai-them)" node docs/drawing/e2e/khai-them.cjs
  E2E_PHONE=1 E2E_OUT="$(out khai-them)" node docs/drawing/e2e/khai-them.cjs
  E2E_PHONE=1 E2E_OUT="$(out sua-khai-bao)" node docs/drawing/e2e/sua-khai-bao.cjs
}
case "${E2E_GROUP:-all}" in
  workspace) workspace_tests ;;
  viewer) viewer_tests ;;
  workflow) workflow_tests ;;
  all) viewer_tests; workflow_tests ;;
  *) echo "E2E_GROUP không hợp lệ: $E2E_GROUP" >&2; exit 2 ;;
esac
