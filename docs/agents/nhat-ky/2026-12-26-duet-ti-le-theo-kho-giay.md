# Nhật ký Duet · 26/12/2026 · Tỉ lệ theo khổ giấy

- Lỗi tìm thấy: bình đồ PDF ghi "TỈ LỆ: 1:1000 (A1), 1:2000 (A3)" luôn bị đọc là 1:1000. Trang khổ A3 vì vậy có chiều dài và bán kính chỉ bằng một nửa mà không có cảnh báo về khổ giấy. Bản vẽ chỉ ghi "1:1000 (A1)" nhưng in ra A3 cũng sai như vậy.
- Đã sửa trong `parsers/pdf.py`: ghép từng tỉ lệ với khổ giấy đứng cạnh nó, đo khổ thật của trang rồi chọn. Chỉ tự chọn khi trang đúng khổ A có ghi, mỗi khổ một tỉ lệ, các tỉ lệ khớp mức thu nhỏ của giấy và trang không còn tỉ lệ nào khác. Còn lại thì nói rõ lý do và để người dùng nhập.
- Dự án đã dựng từ bản vẽ kiểu này trước hôm nay cần tải lại PDF để tính lại.
- Còn yếu: tờ kéo dài (ví dụ A3 dài 891 mm) không được tự nhận khổ; bản quét và ảnh chưa đọc tỉ lệ in trong hình.
