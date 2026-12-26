# Nhật ký Duet · 27/12/2026 · Đơn vị bản vẽ DXF

- Trước đây bản vẽ DXF vẽ bằng milimét bị đọc như mét: tuyến dài gấp 1.000 lần, không lên bản đồ, và người dùng phải tự đổi tệp. Người chỉ có điện thoại không làm được.
- Giờ `parsers/dxf.py` đổi cả bản vẽ sang mét khi tọa độ chỉ khớp hệ dự án sau khi đổi đơn vị. Thử đơn vị khai trong tệp trước, rồi tới milimét. Kết quả luôn kèm dòng báo đã đổi.
- Không tin phần khai trong tệp: AutoCAD hay ghi milimét cho bản vẽ bằng mét. Tọa độ khớp khi đọc là mét thì giữ nguyên.
- Test tìm ra một lỗi trong bản nháp: xét đơn vị theo từng lớp thì khung bản vẽ ở gốc tọa độ không được đổi và thành nét dài nhất. Vì vậy đơn vị được xác định một lần cho cả bản vẽ.
- Dự án cũ tải từ bản vẽ milimét sẽ được đổi đúng khi xử lý lại.
- Còn yếu: bản vẽ dùng tọa độ cục bộ (không theo hệ dự án) vẫn đọc như mét và chỉ cảnh báo; tọa độ đổi chỗ X, Y vẫn chỉ nhắc. Mới thử bằng tệp tự tạo.
