# Nhật ký Duet · 27/12/2026 · Tim tuyến trong khối của bản vẽ DXF

- Trước đây mọi khối (block) bị bỏ qua và người dùng phải tự phá khối. Giờ `parsers/dxf.py` đọc nét trong khối, kể cả khối lồng nhau, xoay hoặc lật, đúng vị trí trên bản vẽ. Nét ở lớp 0 trong khối mang lớp của khối.
- Dự án cũ không đổi: nét vẽ trực tiếp vẫn đứng trước và giữ số thứ tự; ký hiệu trong khối không trộn vào tim tuyến vẽ trực tiếp.
- Có giới hạn 20.000 nét trong khối và 8 tầng lồng nhau. Khối ít lần chèn được đọc trước vì tim tuyến không phải ký hiệu lặp lại. Test với tệp cố ý phình to bắt được một chỗ treo hơn một phút (khối chèn dạng lưới 900 triệu bản), đã chặn.
- Bản vẽ tham chiếu tệp ngoài (XREF) được báo riêng, vì nét không có trong tệp.
- Còn yếu: khối co giãn không đều biến cung tròn thành elip, phần đó vẫn bị bỏ. Đường SPLINE chưa đọc. Mới thử bằng tệp tự tạo.
