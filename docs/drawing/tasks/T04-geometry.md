# T04 · Tính hình học tuyến

Trạng thái: `todo`

- **Mục tiêu** — Tính tim tuyến và trắc dọc theo lý trình.
- **Đầu vào** — `RoadModel` và lý trình tính toán.
- **Đầu ra** — `point_at`, `tangent_at`, `elev_at`, `grade_at`, `curvature_at`.
- **Đường dẫn được sửa** — `backend/app/drawing/geometry/`, `backend/tests/test_drawing_geometry.py`.
- **Tiêu chí xong** — Kết quả kiểm thử khớp nghiệm giải tích của cung tròn, clothoid và parabol đứng.
- **Phụ thuộc** — Hợp đồng Đợt 1.

## Lệnh test

Từ gốc repo (Python 3.12+, uv và Node.js 24 kèm npm):

```bash
bash scripts/test.sh
```
