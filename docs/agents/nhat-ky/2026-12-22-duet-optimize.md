# 2026-12-22 — Duet, G5 bước đầu (đề xuất biến thể tuyến)

- Thêm `backend/app/drawing/geometry/tangents.py` (giữ IP và góc chuyển hướng, giải lại tiếp đầu/tiếp cuối, ánh xạ lý trình) và `backend/app/drawing/optimize.py` (coordinate descent tất định có `budget`), endpoint `POST /drawing/projects/{id}/variants`.
- Tuyến mẫu: biến thể tốt nhất 8 → 6 vi phạm (hạ PVI Km0+400, kéo dài cong đứng); bình đồ mẫu không giảm được khi giữ IP nên chỉ ghi chú. Đề xuất dựa trên bộ luật demo chưa duyệt; cần kỹ sư quyết định.
