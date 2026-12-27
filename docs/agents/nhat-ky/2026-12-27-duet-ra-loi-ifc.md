# Nhật ký Duet · 27/12/2026 · Rà lỗi đọc IFC

Sửa 10 lỗi do một agent con rà độc lập tìm ra. Kiểm thử mới tự sinh tệp và tự tính đáp án, không dùng bộ xuất của hệ thống:

- Tuyến con dùng chung bình đồ với tuyến mẹ giờ theo vị trí của tuyến mẹ; tìm được bình đồ qua nhiều cấp; tuyến mẹ có bình
  đồ mà tuyến con cũng có bình đồ riêng thì vẫn hiện trong danh sách.
- Cong đứng chia thành nhiều đoạn dốc rất ngắn không còn bị duỗi thẳng (trước đây cao độ sai tới 2,5 m).
- Đọc lý trình phía tới (`IncomingStation`) và lý trình giảm dần. Mốc nghiêng theo dốc đường không làm hỏng cả tệp.
- Clothoid nối thẳng hai cung, và clothoid duỗi thẳng rồi vào ngay một cung.
- Mã EPSG có phiên bản; hệ tọa độ ghi lặp lại; độ dốc làm tròn trên đoạn dài; bộ thuộc tính lớn dùng chung; số làn vô lý.

Còn lại: chưa đọc tuyến có lý trình giảm dần theo đúng chiều (tính tăng dần từ đầu tuyến và có báo), chưa thử với tệp IFC 4.3
do phần mềm thiết kế thật xuất ra ngoài các mẫu công khai đã có.
