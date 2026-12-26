# Nhật ký Duet · 27/12/2026 · Sửa bảng cọc trắc dọc

- Trước đây chỉ một số không đọc rõ là cả bảng trắc dọc bị từ chối, người dùng phải nhập tay. Giờ hệ thống trả lại bảng đọc được, để trống ô không rõ; người dùng sửa, bỏ hoặc thêm cọc rồi tính lại (CCR-033). Bảng đọc thành công cũng mở ra sửa được.
- Đo bằng Tesseract thật trên 24 bản quét tự sinh (110 đến 200 dpi, nghiêng tới 2 độ): 5 bản đọc được ngay; 19 bản bị từ chối đều có bảng trả về. Từ 130 dpi trở lên (13 bản) còn 0 đến 5 ô trống, thiếu 0 đến 2 cọc, nhiều nhất 1 dòng sai. Ở 110 dpi (6 bản) còn 3 đến 4 dòng sai không báo trước, nên phải so từng số.
- Lỗi gặp khi thử: cao độ toàn số tròn bị hiểu là bản vẽ làm tròn thô nên khớp rất lỏng; giờ luôn thử khớp chặt trước.
- Còn yếu: hệ thống chưa chỉ ra chỗ có thể thiếu cọc trong bảng; sửa dở mà đổi tỉ lệ bình đồ thì bảng đang sửa bị mất. Chưa thử với bản quét thật.
