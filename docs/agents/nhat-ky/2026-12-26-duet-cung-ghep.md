# Nhật ký Duet · 26/12/2026 · Cung ghép trên bản quét

Lỗi cuối trong đợt rà bộ đọc bản vẽ: hai cung cùng chiều nối liền trên bản quét ra bán kính sai tới 37%.

- Nguyên nhân: dung sai khớp nét (0,72 điểm giấy) rộng hơn nhiều so với độ run của nét dò (khoảng 0,04), nên một cung đứng thay hai cung mà vẫn "trong dung sai".
- Cách sửa: sau khi khớp, xét từng cung trên khúc nét quanh nó, thử tách đôi và tách ba. Chỉ giữ khi sai số giảm còn dưới 35% cho mỗi cung thêm vào và hai bán kính cạnh nhau lệch ít nhất 15%. Sau đó bỏ cung thừa và đoạn thẳng rất ngắn giữa hai cung.
- Đạo hàm tính bằng công thức thay cho thử từng tham số, nên phần khớp nhanh hơn khoảng năm lần so với bản nháp thử từng tham số. Tuyến 12 chỗ cong mất khoảng 4 giây, hạn đọc là 10 giây.
- Kết quả trên 93 nét dò từ ảnh giả: 90 nét đúng số cung và bán kính lệch dưới 5%. Ba nét còn lại đều có cung rất ngắn (13 đến 17 điểm giấy). Bộ thử đầu 30 nét: bản cũ đúng 21, bản mới đúng 29.
- Nét run mạnh tay (tới 0,22 điểm): tuyến một cung đọc đúng, tuyến ghép có khoảng một phần ba lệch hơn 5%.

Còn yếu: đoạn cong chuyển tiếp hiện thành cung tròn; mép đường vẽ cách tim khoảng 4 điểm giấy thì nét dò có thể nhảy sang mép. Tất cả mới thử trên hình tự sinh.
