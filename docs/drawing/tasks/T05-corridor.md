# T05 · Dựng thân đường 3D

Trạng thái: `todo`

- **Mục tiêu** — Quét mặt cắt ngang dọc tim tuyến và dùng DEM để xác định chân taluy.
- **Đầu vào** — `RoadModel`, hàm hình học tuyến và DEM.
- **Đầu ra** — `corridor.glb` và `cut_fill.json`.
- **Đường dẫn được sửa** — `backend/app/drawing/corridor/`, `backend/tests/test_drawing_corridor.py`.
- **Tiêu chí xong** — GLB mở được. Cao độ tim khớp trắc dọc trong sai số ±1 cm tại ba lý trình kiểm tra.
- **Phụ thuộc** — T04 và T06. Cần có trimesh và DEM mẫu.

## Lệnh test

```bash
/home/trieupdh/projects/tcvn-copilot/.venv/bin/python -m pytest -q
```
