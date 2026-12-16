# T10 · Xuất phiếu Excel

Trạng thái: `todo`

- **Mục tiêu** — Xuất phiếu kiểm tra có số đo, yêu cầu, căn cứ và lý trình.
- **Đầu vào** — `Violation[]`.
- **Đầu ra** — Tệp Excel.
- **Đường dẫn được sửa** — `backend/app/drawing/report.py`, `backend/tests/test_drawing_report.py`.
- **Tiêu chí xong** — Tệp mở được bằng openpyxl, có đủ cột và số dòng dữ liệu bằng số sai phạm.
- **Phụ thuộc** — Hợp đồng Đợt 1. Cần có openpyxl.

## Lệnh test

Từ gốc repo (Python 3.12+, uv và Node.js 24 kèm npm):

```bash
bash scripts/test.sh
```
