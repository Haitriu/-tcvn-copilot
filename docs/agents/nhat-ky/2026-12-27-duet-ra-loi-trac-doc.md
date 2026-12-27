# Nhật ký Duet · 27/12/2026 · Rà lỗi đọc trắc dọc và mặt cắt

Một agent con rà độc lập, tìm ra 10 lỗi và chạy lại được cả 10. Đã sửa:

1. Dòng "Cao độ tim đường tự nhiên", hoặc "hiện trạng" xuống dòng, bị lấy làm cao độ thiết kế.
2. Mặt cắt bỏ rơi dải ngoài cùng rồi điền lề bằng 0. Giờ có dấu hiệu thiếu dải thì không tự điền.
3. Cong đứng kết thúc đúng cuối tuyến bị bỏ đỉnh, cao độ sai tới hơn 1 m mà không báo.
4. Số âm trên bản quét mất dấu trừ. Giờ tìm nét ngang ngắn trước chữ số trên ảnh.
5. Lý trình không liên tục làm sai chiều dài. Giờ so với dòng cộng dồn, lệch một chỗ thì dùng cộng dồn và báo.
6. Cọc đầu hoặc cuối sát cọc bên cạnh mà thiếu cao độ: trước bị bỏ qua hoặc hỏng cả lần đọc.
7. Tên dải lấy nhầm của mặt cắt nằm sát bên dưới.
8. Hai cong đứng chạm nhau bị chính hệ thống từ chối vì làm tròn.
9. "1.020" ở dòng cộng dồn bị hiểu là 1,02 m; "1.505,00" không đọc được.
10. Bảng hàng thấp bị ghép tên hai dòng.

Còn lại: ba mặt cắt xếp chồng rất sát nhau thì mặt cắt giữa vẫn có thể lấy nhầm tên. Hai tờ rời cùng tính cộng dồn lại từ 0
và cùng một cao độ phẳng thì bị gộp làm một. Bản quét mờ có thể vẫn để trống vài số cho người dùng điền.
Mới thử bằng bản vẽ tự tạo.
