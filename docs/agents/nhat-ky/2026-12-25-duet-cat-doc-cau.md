# Nhật ký Duet · 25/12/2026 · Mặt cắt dọc cầu (CCR-016)

- Thêm `app/infra/long_section.py`, hai đầu gọi `bridge-section`, tờ "Cắt dọc cầu" trong 2D CAD.
- Đối chiếu với mặt cắt ngang tại 10 lý trình và 3 vị trí cách tim trên tuyến cong.
- Bài trình duyệt chạy trong CI ở khổ 1440, 768 và 390. Chưa thử điện thoại thật.
- Tuyến mẫu trong test mặt cắt trước đây không có siêu cao dù chú thích ghi có. Đã thêm siêu cao thật; mặt cắt ngang và dọc đều vẫn khớp.
