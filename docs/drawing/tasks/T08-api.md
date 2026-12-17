# T08 · Tích hợp API xử lý bản vẽ

Trạng thái: `todo`

- **Mục tiêu** — Ghép luồng tải bản vẽ, xử lý bằng Job và trả kết quả qua router Drawing.
- **Đầu vào** — Dữ liệu dự án, bản vẽ và lớp đối chiếu qua API.
- **Đầu ra** — Trạng thái xử lý, mô hình, GLB, danh sách sai phạm và Excel.
- **Đường dẫn được sửa** — `backend/app/drawing/router.py`, `backend/app/drawing/pipeline.py`, `backend/app/jobs/handlers.py`, `backend/tests/test_drawing_integration.py`.
- **Tiêu chí xong** — Test API đi từ tệp mẫu qua Job đến kết quả và khớp đáp án lỗi gài sẵn.
- **Phụ thuộc** — T02 đến T07 và T10.

## Lệnh test

Từ gốc repo (Python 3.12+, uv và Node.js 24 kèm npm):

```bash
bash scripts/test.sh
```
