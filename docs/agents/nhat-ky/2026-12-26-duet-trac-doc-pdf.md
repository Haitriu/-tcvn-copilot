# Nhật ký Duet · 26/12/2026 · Đọc trắc dọc từ PDF

- Đọc cao độ thiết kế từng cọc rồi khớp thành ít đỉnh đổi dốc nhất kèm cong đứng parabol.
- Bản vẽ giả `trac_doc_mau_gia.pdf`: đỉnh lệch dưới 0,3 m, cong đứng lệch dưới 1,5 m, bán kính khớp nhãn R trên bản vẽ.
- Tuyến giả 9 km, 17 đỉnh: khớp đủ, mất khoảng 6 giây. Dài hơn nữa có thể vượt hạn 10 giây, khi đó chọn từng trang.
- Chưa thử bản vẽ trắc dọc thật. Tên dòng trong bảng theo cách gọi thường gặp, bản vẽ dùng tên khác sẽ bị từ chối.
- Chưa đọc: bản quét, cao độ tự nhiên, bảng yếu tố cong nằm.
- Lỗi gặp ở PR trước: tệp DXF mang kiểu `image/vnd.dxf` nên bị nhầm là ảnh. CI bắt được; khi đổi ô chọn tệp phải chạy mọi E2E có tải tệp.
