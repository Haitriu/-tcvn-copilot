#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
umask 077
export PYTHONPATH="$PWD/backend" ENV=dev LLM_PROVIDER=fake EMBEDDER=auto PERSONAL_AI=1
# Lần đầu, hoặc sau khi lấy mã mới: cài đúng phiên bản thư viện đã khóa.
command -v uv >/dev/null || { echo "Cần cài uv trước: https://docs.astral.sh/uv/"; exit 1; }
echo "Đang kiểm tra thư viện…"
uv sync --frozen --quiet
if [[ ! -e frontend/node_modules/.package-lock.json || frontend/package-lock.json -nt frontend/node_modules/.package-lock.json ]]; then
    (cd frontend && npm ci --no-audit --no-fund)
fi
python="$PWD/.venv/bin/python"
export DATA_DIR="$PWD/data/drawing-demo" UPLOAD_DIR="$PWD/data/drawing-demo/uploads"
export DATABASE_URL="sqlite:///$DATA_DIR/demo.db" RULES_PATH="$PWD/data/samples/rules_sample.yaml"
mkdir -p "$DATA_DIR"
exec 9>"$DATA_DIR/session.lock"
flock -n 9 || { echo "Demo đang chạy, hãy xem cửa sổ Terminal đã mở."; exit 1; }
# Giữ khóa qua các lần mở để không phải đăng nhập lại.
[[ -s "$DATA_DIR/jwt" ]] || "$python" -c 'import secrets; print(secrets.token_hex(32))' > "$DATA_DIR/jwt"
export JWT_SECRET="$(cat "$DATA_DIR/jwt")"
# Chỉ gồm chữ số để gõ nhanh trên bàn phím điện thoại.
if [[ ! -s "$DATA_DIR/password" ]]; then
    "$python" -c 'import secrets; print(f"{secrets.randbelow(10**14):014d}")' > "$DATA_DIR/password"
fi
password="$(cat "$DATA_DIR/password")"
if [[ ! -e "$DATA_DIR/initialized" ]]; then
    ADMIN_PASSWORD="$password" "$python" -m app.auth.create_admin --username demo
    touch "$DATA_DIR/initialized"
fi
"$python" - <<'PY'
import socket
for port in (8000,5173):
    try:
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("127.0.0.1",port))
    except OSError as error:
        raise SystemExit(f"Không thể mở cổng {port} trên máy này. {error}") from error
PY
pids=()
stop_demo() {
    for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
    wait || true
}
trap stop_demo EXIT
trap 'exit 0' INT TERM HUP
"$python" -m uvicorn app.api.main:app --host 127.0.0.1 --port 8000 > "$DATA_DIR/api.log" 2>&1 &
pids+=("$!")
"$python" -m app.jobs.worker > "$DATA_DIR/worker.log" 2>&1 &
pids+=("$!")
url=http://127.0.0.1:5173
address="$url"
web=()
if [[ -n "${CODESPACE_NAME:-}" ]]; then
    # Trên GitHub Codespaces: mở qua địa chỉ của GitHub, dùng bản đã đóng gói để điện thoại tải nhanh.
    address="https://$CODESPACE_NAME-5173.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-app.github.dev}"
    echo "Đang đóng gói giao diện…"
    (cd frontend && node node_modules/vite/bin/vite.js build --logLevel warn)
    web=(preview)
fi
(cd frontend && exec node node_modules/vite/bin/vite.js "${web[@]}" --host 127.0.0.1 --port 5173 --strictPort) > "$DATA_DIR/web.log" 2>&1 &
pids+=("$!")
echo "Đang khởi động Duyệt Đường Drawing…"
for i in {1..80}; do
    for pid in "${pids[@]}"; do
        kill -0 "$pid" 2>/dev/null || { tail -n 10 "$DATA_DIR"/*.log; exit 1; }
    done
    if curl -fs --noproxy '*' --max-time 2 "$url/api/health" | grep -q '"ok"' && curl -fs --noproxy '*' --max-time 2 "$url/" >/dev/null; then
        printf '\n%s\nTài khoản thử     demo\nMật khẩu thử      %s\n\nChọn Duyệt bản vẽ. Tệp mẫu nằm ở\n%s/samples/drawing/tuyen_mau.xml\n\nGiữ cửa sổ này mở. Nhấn Ctrl+C để dừng.\n' "$address" "$password" "$PWD"
        [[ "$address" == "$url" ]] && { xdg-open "$url" 9>&- >/dev/null 2>&1 || true; }
        wait -n "${pids[@]}" || true
        echo "Một dịch vụ đã dừng. Xem nhật ký trong $DATA_DIR"
        exit 1
    fi
    sleep 0.5
done
echo "Chưa kết nối được. Xem nhật ký trong $DATA_DIR"
exit 1
