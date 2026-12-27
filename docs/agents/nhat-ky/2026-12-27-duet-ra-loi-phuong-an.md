# Nhật ký Duet · 27/12/2026 · Rà lỗi phần tìm phương án

Một agent soi độc lập phần tìm phương án, chi phí và chia nhịp, tìm ra 6 lỗi chạy lại được. Đã sửa:

1. Áp dụng phương án đổi bình đồ xong thì thường không dựng lại được, vì trắc dọc hụt khoảng 1e-9 m ở cuối tuyến. Trên tuyến mẫu lỗi này xảy ra mọi lần.
2. Cùng nguyên nhân đó, khi ưu tiên rẻ hơn thì phương án sửa được nhiều vi phạm nhất bị loại mà không báo.
3. Có phương án "rẻ hơn" chỉ nhờ sai số phép đo, thậm chí đắt hơn trong bảng.
4. Cầu báo "giữ nguyên" nhưng mặt cầu bị nghiêng thêm tới 0,49 m ở mép, do siêu cao dời theo đường cong kề.
5. Đổi thiết lập dự án rồi áp dụng thì nhận phương án khác phương án đã xem (CCR-038).
6. Tìm cách chia nhịp từ chối dầm cao 1,62 m với câu báo sai.

Sửa thêm: trắc dọc vẽ vượt quá tuyến không còn làm đổi cao độ cuối tuyến.
