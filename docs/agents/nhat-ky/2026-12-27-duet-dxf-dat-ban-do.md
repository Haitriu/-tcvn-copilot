# Nhật ký Duet · 27/12/2026 · Đặt bản vẽ DXF lên bản đồ

- Bản vẽ DXF dùng tọa độ cục bộ trước đây không dùng được: nét bị khóa trong danh sách. Giờ người dùng chọn nét, bấm chỗ đầu và cuối tuyến trên bản đồ, chọn đơn vị, rồi kiểm như bản vẽ có tọa độ thật (CCR-032).
- Tuyến giữ đúng chiều dài và bán kính của bản vẽ. Hai điểm chỉ cho vị trí và hướng; độ chênh được ghi ra.
- Xem trên khung điện thoại thấy hai chỗ gây hiểu nhầm (chiều dài milimét ghi là mét, cảnh báo nói ngược với hướng dẫn), đã sửa. Ô nhập và nút trong khung này cao tối thiểu 44 px.
- Lượt sau: thêm ô **Lật hình** cho bản vẽ cục bộ ghi X là hướng Bắc (tuyến rẽ ngược chiều so với thực tế). Chữ trên hình xem trước bị bé với bản vẽ milimét, đã sửa.
- Còn yếu: hệ thống không tự biết bản vẽ cục bộ có bị lật hay không, người dùng phải nhìn hình mà chọn. IFC và LandXML tọa độ cục bộ chưa đặt được. Mới thử bằng tệp tự tạo.
