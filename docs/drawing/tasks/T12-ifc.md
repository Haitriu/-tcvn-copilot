# T12 · Hiển thị mô hình IFC (tùy chọn)

Trạng thái: `todo`

- **Mục tiêu** — Chuyển mô hình IFC sang GLB và giữ thông tin đặt vị trí để hiển thị trên bản đồ.
- **Đầu vào** — Tệp IFC 4.3 và thông tin hệ tọa độ hoặc ma trận đặt vị trí.
- **Đầu ra** — GLB và thông tin đặt vị trí.
- **Đường dẫn được sửa** — `backend/app/drawing/parsers/ifc.py`, `backend/tests/test_drawing_ifc.py`.
- **Tiêu chí xong** — GLB mở được và mô hình mẫu hiển thị đúng vị trí đã biết trên bản đồ.
- **Phụ thuộc** — Hợp đồng Đợt 1. Cần có ifcopenshell và tệp IFC mẫu có vị trí tham chiếu.

## Lệnh test

Từ gốc repo (Python 3.12+, uv và Node.js 24 kèm npm):

```bash
bash scripts/test.sh
```
