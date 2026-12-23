# Nhật ký Duet · 23/12/2026 · Mặt cắt ngang tính từ mô hình

- Thêm `app/infra/section.py` và hai đầu gọi mặt cắt (CCR-004). Tờ **Mặt cắt** trong 2D CAD giờ vẽ đúng tỉ lệ bản mặt cầu, trụ, mố, cầu dẫn tại lý trình đang chọn, có nút **Tải DXF**.
- Đúng vị trí nối hai nhịp thì vẽ nhịp dày hơn, vì đỉnh trụ nằm dưới nhịp đó.
- Đã kiểm bằng cách cố ý làm sai bốn chỗ trong mã, test đều đỏ. Bài `SECTIONS=1` trên trình duyệt đạt.
