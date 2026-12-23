# Dùng chung cho trien-khai.sh và khoi-phuc.sh: có DOMAIN thì chạy HTTPS bằng Caddy, không có thì mở đường dẫn tạm.
domain="$(sed -n 's/^DOMAIN=//p' .env 2>/dev/null || true)"
if [[ -n "$domain" ]]; then mode=https; else mode=tam; fi
compose=(docker compose -f docker-compose.yml -f "deploy/compose.$mode.yml")
