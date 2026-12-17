# T07 · Kiểm tra hình học và vị trí

Trạng thái: `todo`

- **Mục tiêu** — So sánh số đo từ tuyến với ngưỡng đã xác minh và gắn căn cứ cho từng sai phạm.
- **Đầu vào** — `RoadModel`, `rules/cao_toc_v1.yaml` cùng dữ liệu địa lý tương ứng với từng luật G.
- **Đầu ra** — `Violation[]`.
- **Đường dẫn được sửa** — `backend/app/drawing/checks/`, `backend/tests/test_drawing_checks.py`.
- **Tiêu chí xong** — Bắt đủ lỗi trong đáp án T01 và không báo sai trên tuyến sạch. Chốt cách hiển thị nhãn “ngưỡng chưa xác minh” trước khi triển khai vì `Violation` chưa có trường riêng.
- **Phụ thuộc** — T01 và T04. Các luật G cần thêm T05, T06 và dữ liệu địa lý. Kiểm thử theo tiêu chuẩn cần bộ ngưỡng đã được xác minh.

## Lệnh test

Từ gốc repo (Python 3.12+, uv và Node.js 24 kèm npm):

```bash
bash scripts/test.sh
```
