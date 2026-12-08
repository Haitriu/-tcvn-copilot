# TCVN-Copilot

Trợ lý AI rà soát hồ sơ thiết kế, dự toán và kiểm tra tuân thủ tiêu chuẩn ngành giao thông.
Kiến trúc: `docs/architecture.md` · Đánh giá ý tưởng: `docs/evaluation.md` · Hướng dẫn thành viên nạp dữ liệu: `docs/data-contributor-guide.md`.

## Chạy thử trên máy phát triển
```bash
uv sync
export DATABASE_URL=sqlite:///./data/app.db ADMIN_PASSWORD='mat-khau-dai-it-nhat-10-ky-tu'
PYTHONPATH=backend uv run python -m app.auth.create_admin --username admin   # tạo quản trị viên đầu tiên
PYTHONPATH=backend uv run uvicorn app.api.main:app --port 8000 &            # API
PYTHONPATH=backend uv run python -m app.jobs.worker &                        # worker xử lý tác vụ nền
cd frontend && npm install && npm run dev                                    # giao diện http://localhost:5173
PYTHONPATH=backend uv run pytest -q                                           # chạy test
```
Biến môi trường chính: `RULES_PATH` (luật ngưỡng YAML, mẫu ở `data/samples/rules_sample.yaml`), `LLM_PROVIDER` (`fake`|`claude`; `claude` cần `ANTHROPIC_API_KEY`), `EMBEDDER` (`fake`|`bge-m3`).

## Triển khai VPS
`cp deploy/.env.example .env`, điền giá trị, rồi `docker compose up -d --build`. Tạo admin đầu tiên:
`docker compose exec -e ADMIN_PASSWORD=... api python -m app.auth.create_admin --username admin`.
Lưu ý: bộ tệp Docker chưa được chạy thử (máy phát triển không có Docker) — kiểm tra lần đầu trên VPS.

## Quy trình thành viên
Nạp văn bản (ghi rõ nguồn) → nạp danh mục/quan hệ hiệu lực (CSV mẫu ở `data/samples/`) → Re-index → đánh giá bằng golden set → admin promote.

**TLS:** cổng web (80) chỉ phục vụ HTTP — bắt buộc đặt sau lớp TLS (Caddy/Cloudflare/nginx-ssl) trước khi người dùng thật đăng nhập; không mở cổng 80 trực tiếp ra Internet.
