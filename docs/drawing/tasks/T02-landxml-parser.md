# T02 · Đọc LandXML

Trạng thái: `todo`

- **Mục tiêu** — Đọc tim tuyến, trắc dọc và mặt cắt ngang từ LandXML 1.2.
- **Đầu vào** — Tệp LandXML và thông tin dự án.
- **Đầu ra** — `RoadModel` cùng cảnh báo về dữ liệu thiếu.
- **Đường dẫn được sửa** — `backend/app/drawing/parsers/landxml.py`, `backend/tests/test_drawing_landxml.py`.
- **Tiêu chí xong** — Khớp số yếu tố, bán kính và lý trình của mẫu. Sai số vị trí dưới 1 cm.
- **Phụ thuộc** — T01. Cần có lxml.

## Lệnh test

Từ gốc repo (Python 3.12+, uv và Node.js 24 kèm npm):

```bash
bash scripts/test.sh
```
