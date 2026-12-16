# T09 · Bản đồ và mô hình 3D

Trạng thái: `todo`

- **Mục tiêu** — Hiển thị tuyến, cọc Km và sai phạm, đồng thời đưa camera đến vị trí được chọn.
- **Đầu vào** — API Drawing, dữ liệu bản đồ nền và tùy chọn nguồn địa hình.
- **Đầu ra** — Giao diện Cesium 2D/3D, danh sách sai phạm và nút tải Excel.
- **Đường dẫn được sửa** — `frontend/src/drawing/`, điểm vào giao diện trong `frontend/src/`, `frontend/package.json`, `frontend/package-lock.json`, `e2e/drawing.spec.ts`.
- **Tiêu chí xong** — Build frontend thành công và kịch bản demo bước 1–7 chạy được trên trình duyệt.
- **Phụ thuộc** — Có thể bắt đầu với API stub Đợt 1. Ghép dữ liệu thật sau T08. Cần có CesiumJS, resium và Playwright.

## Lệnh test

```bash
/home/trieupdh/projects/tcvn-copilot/.venv/bin/python -m pytest -q
npm --prefix frontend run build
```
