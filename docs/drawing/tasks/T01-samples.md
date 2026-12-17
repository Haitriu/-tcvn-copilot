# T01 · Sinh dữ liệu mẫu

Trạng thái: `todo`

- **Mục tiêu** — Tạo đoạn tuyến có lý trình và lỗi gài sẵn để kiểm thử cả luồng.
- **Đầu vào** — Tham số tuyến và các lỗi cần gài.
- **Đầu ra** — `tuyen_mau.xml`, `tuyen_mau.dxf`, `expected_violations.json`.
- **Đường dẫn được sửa** — `backend/app/drawing/samples/`, `samples/drawing/`, `backend/tests/test_drawing_samples.py`.
- **Tiêu chí xong** — Hai tệp mở được bằng lxml và ezdxf. Đáp án ghi ít nhất 6 lỗi cùng lý trình đã biết.
- **Phụ thuộc** — Hợp đồng Đợt 1. Cần có lxml và ezdxf.

## Lệnh test

Từ gốc repo (Python 3.12+, uv và Node.js 24 kèm npm):

```bash
bash scripts/test.sh
```
