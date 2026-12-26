# Nhật ký Duet · 26/12/2026 · Đọc bảng số trên bản quét

Trước đây trắc dọc và mặt cắt chỉ đọc được từ PDF có chữ. Giờ đọc được cả PDF quét và ảnh JPEG, PNG (`parsers/scan_text.py`).

- Cách làm: dựng thẳng và làm sạch hình trong tiến trình con có giới hạn, xóa đường kẻ, chạy Tesseract hai chiều (chữ nằm và số viết dọc), đặt chữ vào một PDF trắng đúng vị trí rồi dùng lại hai bộ đọc sẵn có.
- Số chưa chắc được cắt riêng ra đọc lại. Hai lần đọc khác nhau thì đọc lần thứ ba, phải có hai lần giống nhau mới nhận.
- Chốt chặn riêng cho bản quét: mặt cắt chỉ tự điền khi đọc được số tổng khớp các dải; trắc dọc bị từ chối khi hai dòng khoảng cách không khớp, khi có ô cao độ không đọc rõ, hoặc khi có đoạn dốc dưới 4 cọc. Kết quả luôn kèm lời nhắc đối chiếu.
- Thử trên 36 bản quét mô phỏng (150 đến 300 dpi, nghiêng tới 2,5 độ): mặt cắt đúng 12/12; trắc dọc đúng 15/24, 9 bản còn lại bị từ chối có lý do. Không bản nào trả số sai. Mỗi trang mất khoảng 4 đến 12 giây.
- Bộ kiểm giờ chạy numpy một luồng BLAS như tiến trình đọc PDF. Chạy bốn nhóm bài song song từng làm bài đo thời gian của phần khớp cung báo quá hạn (3,5 giây thành 118 giây).

Còn yếu: mới thử với bản quét tự sinh từ hai bản vẽ mẫu; giấy cong hoặc ảnh chụp chéo chưa được nắn; dưới 150 dpi hay bị từ chối; máy chưa cài Tesseract tiếng Việt thì chỉ báo để nhập tay. CI không cài Tesseract nên ở đó chỉ chạy các bài dùng bộ đọc giả.
