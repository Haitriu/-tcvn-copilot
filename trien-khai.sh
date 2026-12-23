#!/usr/bin/env bash
# Đưa hệ thống lên web, để người dùng chỉ cần mở trang và đăng nhập. Có tên miền thì chạy trên máy chủ;
# chưa có thì chạy ngay trên máy này và nhận một địa chỉ https tạm để dùng thử.
# Chạy lại bất cứ lúc nào để cập nhật: mật khẩu và dữ liệu cũ được giữ nguyên.
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
umask 077
docker compose version >/dev/null 2>&1 || { echo "Máy này chưa có Docker. Cài theo https://docs.docker.com/engine/install/ rồi chạy lại."; exit 1; }
secret() { od -An -N32 -tx1 /dev/urandom | tr -d ' \n'; }

if [[ ! -e .env ]]; then
  echo "Thiết lập lần đầu. Bỏ trống mục nào thì nhấn Enter, sau này sửa trong tệp .env."
  read -rp "Tên miền đã trỏ về máy này, ví dụ duyetcau.vn. Chưa có thì nhấn Enter để nhận địa chỉ tạm: " domain
  [[ "$domain" =~ ^[A-Za-z0-9.-]*$ ]] || { echo "Tên miền không hợp lệ."; exit 1; }
  read -rsp "API key của Anthropic (không hiện khi gõ): " key; echo
  read -rp "Trần tiền AI mỗi tháng cho cả hệ thống, USD [20]: " total
  read -rp "Hạn mức AI mỗi người mỗi tháng, USD [0.5]: " each
  google=""  # Google chỉ nhận địa chỉ cố định, nên địa chỉ tạm không dùng được nút này.
  [[ -z "$domain" ]] || read -rp "Google Client ID, nếu muốn có nút Google: " google
  for value in "${total:=20}" "${each:=0.5}"; do
    [[ "$value" =~ ^[0-9]+([.][0-9]+)?$ ]] || { echo "Số tiền không hợp lệ: $value"; exit 1; }
  done
  for value in "$key" "$google"; do
    [[ "$value" =~ ^[A-Za-z0-9._-]*$ ]] || { echo "Key hoặc Client ID có ký tự lạ. Hãy chép lại."; exit 1; }
  done
  cat > .env.moi <<ENV
DOMAIN=$domain
POSTGRES_PASSWORD=$(secret)
JWT_SECRET=$(secret)
ANTHROPIC_API_KEY=$key
OPEN_SIGNUP=1
GOOGLE_CLIENT_ID=$google
AI_USER_MONTHLY_USD=$each
AI_TOTAL_MONTHLY_USD=$total
MAX_UPLOAD_MB=50
ENV
  mv .env.moi .env
fi
. deploy/compose.sh

"${compose[@]}" up -d --build --remove-orphans
echo "Đang chờ hệ thống sẵn sàng…"
for _ in {1..60}; do
  "${compose[@]}" exec -T api python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health', timeout=2)" 2>/dev/null && ready=1 && break
  sleep 2
done
[[ "${ready:-}" ]] || { echo "Hệ thống chưa chạy được. Xem lỗi bằng: ${compose[*]} logs api"; exit 1; }

password="$(secret | cut -c1-20)"
if ADMIN_PASSWORD="$password" "${compose[@]}" exec -T -e ADMIN_PASSWORD api python -m app.auth.create_admin --username admin >/dev/null 2>&1; then
  echo "Tài khoản quản trị: admin"
  echo "Mật khẩu (chỉ hiện một lần, hãy lưu lại): $password"
fi
"${compose[@]}" exec api python -m app.ingest.official || echo "Chưa nạp được văn bản pháp luật. Chạy lại lệnh này sau."
if [[ "$mode" == https ]]; then
  echo "Xong. Mở https://$domain trên máy tính hoặc điện thoại."
  exit 0
fi
for _ in {1..30}; do
  # Chỉ đọc nhật ký từ lần khởi động gần nhất: các địa chỉ trước đó đã hết hiệu lực.
  since="$(docker inspect -f '{{.State.StartedAt}}' "$("${compose[@]}" ps -aq tunnel)" 2>/dev/null || true)"
  link="$("${compose[@]}" logs --no-log-prefix --since "$since" tunnel 2>/dev/null | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | grep -v '//api\.' | tail -1 || true)"
  [[ -n "$link" ]] && break
  sleep 2
done
[[ "$link" ]] || { echo "Chưa nhận được địa chỉ tạm. Xem lỗi bằng: ${compose[*]} logs tunnel"; exit 1; }
echo "Xong. Mở $link trên máy tính hoặc điện thoại."
echo "Ai có địa chỉ này đều đăng ký được. Địa chỉ chỉ chạy khi máy này đang bật, và đổi mỗi lần khởi động lại."
echo "Xem lại địa chỉ: chạy lại lệnh này. Dừng hẳn: ${compose[*]} stop"
