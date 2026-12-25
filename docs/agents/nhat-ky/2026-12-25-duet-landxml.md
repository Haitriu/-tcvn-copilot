# Nhật ký Duet · 25/12/2026 · Đọc tệp LandXML

- Người dùng yêu cầu làm liên tục và cho biết Dot chỉ cập nhật thi thoảng, nên Duet nhận phần lớn việc.
- Thử 9 tệp LandXML do phần mềm khác xuất (lấy từ GitHub, không đưa vào kho): trình đọc từ chối 7 tệp. Lý do: bản 1.1, đơn vị feet, hai đường cong nối nhau, chuyển tiếp bậc ba.
- CCR-010: đọc siêu cao từ LandXML. Mọi mốc của đoạn nối đi theo đường cong khi tìm phương án.
- Tiếp theo: đọc được các tệp bị từ chối.
- CCR-011: đọc LandXML 1.1, đơn vị feet, clothoid nối hai cung, và so vị trí dựng lại với tọa độ trong tệp. Đọc được 8 trên 9 tệp đã thử.
- Chọn tuyến khi LandXML có nhiều tuyến; đã thử tệp thật có 111 tuyến. Tệp hỏng được báo ngay khi tải lên.
- Sửa ô chọn tệp tràn khung trên điện thoại, dòng chọn tuyến cao tối thiểu 44 px.
- CCR-012: khai thêm mặt cắt ngang, trắc dọc cho bản vẽ chỉ có bình đồ. Sửa lỗi báo đạt khi mặt cắt không khai lề hoặc dải phân cách.
