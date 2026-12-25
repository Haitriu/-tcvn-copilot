# Nhật ký Duet · 25/12/2026 · Siêu cao cho tuyến tự vẽ

- Người dùng nhập siêu cao và chiều dài đoạn nối tại từng đường cong (CCR-009). Mặt đường 3D, mặt cầu, mặt cắt ngang và luật siêu cao dùng ngay.
- Lộ ra lỗi cũ: phương án đổi bán kính dời bảng siêu cao lệch khoảng 3 m so với đường cong mới. Đã sửa, có test so với tuyến vẽ thẳng bằng bán kính mới.
- Kiểm: 1.256 test đạt, 9 phép thử đột biến bị bắt (một phép lọt lần đầu, đã thêm test), bài E2E cầu vượt đạt với siêu cao 4 %, khung iPhone 13 giả lập không tràn.
- Chưa có: dốc ngang hai mái trên đoạn thẳng, luật kiểm chiều dài đoạn nối. Quy ước đặt đoạn nối chưa có kỹ sư xác nhận.
