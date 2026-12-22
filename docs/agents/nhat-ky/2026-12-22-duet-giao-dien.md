# Nhật ký Duet · Giao diện quy trình (22/12/2026)

- Trang kết quả gồm bản đồ bên trái và bảng công cụ theo thẻ bên phải: Kiểm tiêu chuẩn, Phương án, Đặt cầu, Giao cắt.
- G5: áp dụng phương án tạo phiên bản bản vẽ mới (`POST …/variants/apply`), máy chủ tính lại phương án thay vì nhận hình học từ trình duyệt. Quay lại phiên bản cũ bằng `POST …/revisions/{id}/restore`. Pipeline nhận thêm đầu vào `road_model`.
