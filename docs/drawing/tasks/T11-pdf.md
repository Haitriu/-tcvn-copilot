# T11 · Đọc PDF bản vẽ (tùy chọn)

Trạng thái: `todo`

- **Mục tiêu** — Trích thông tin từ PDF vector qua PyMuPDF và interface LLM.
- **Đầu vào** — PDF vector của hồ sơ bản vẽ.
- **Đầu ra** — JSON chứa khung tên, cấp đường và bảng yếu tố cong.
- **Đường dẫn được sửa** — `backend/app/drawing/parsers/pdf.py`, `backend/tests/test_drawing_pdf.py`.
- **Tiêu chí xong** — Trích đúng thông tin đã đối chiếu trên hai tệp mẫu. Test tự động dùng Fake LLM.
- **Phụ thuộc** — Hợp đồng Đợt 1. Cần có PyMuPDF và hai PDF mẫu.

## Lệnh test

Từ gốc repo (Python 3.12+, uv và Node.js 24 kèm npm):

```bash
bash scripts/test.sh
```
