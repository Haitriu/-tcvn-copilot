# T06 · Chuyển tọa độ và tra DEM

Trạng thái: `todo`

- **Mục tiêu** — Chuyển tọa độ tuyến và tra cao độ từ dữ liệu địa hình cục bộ.
- **Đầu vào** — Mã EPSG, tọa độ VN-2000 hoặc WGS84, DEM và ranh giới Việt Nam.
- **Đầu ra** — Tọa độ đã chuyển, cao độ DEM và cảnh báo ngoài phạm vi.
- **Đường dẫn được sửa** — `backend/app/drawing/geo/`, `backend/tests/test_drawing_geo.py`.
- **Tiêu chí xong** — Sai số dưới 1 m so với điểm chuẩn. Có cảnh báo khi tuyến nằm ngoài Việt Nam.
- **Phụ thuộc** — Hợp đồng Đợt 1. Cần có pyproj, rasterio, shapely và dữ liệu nền cục bộ.

## Lệnh test

```bash
/home/trieupdh/projects/tcvn-copilot/.venv/bin/python -m pytest -q
```
