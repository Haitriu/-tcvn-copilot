# Nhật ký Duet · 26/12/2026 · Chi phí cầu trong Xưởng 3D

- Thẻ "Khối lượng & tệp" có thêm "Chi phí sơ bộ": năm đơn giá do người dùng nhập, nhân với thể tích đang có. Không có đơn giá sẵn, chỉ lưu trên trình duyệt.
- Sửa nhịp, trụ, móng thì tổng đổi theo. So với bản lúc mở xưởng hoặc bản người dùng đặt làm mốc.
- Khoản chưa có đơn giá được nêu tên, không coi là 0.
- Chỉ đổi giao diện. Bài `studio.cjs` kiểm tổng bằng thể tích nhân đơn giá, sửa nhịp thì giảm, hoàn tác thì về đúng số cũ.
- Chưa có: hệ thống tự thử nhiều cách chia nhịp rồi xếp theo chi phí; nối chi phí cầu vào phần tìm phương án tuyến.
