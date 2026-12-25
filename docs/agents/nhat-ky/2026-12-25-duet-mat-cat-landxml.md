# Nhật ký Duet · 25/12/2026 · mặt cắt ngang trong LandXML

- Xem 9 tệp mẫu công khai: 5 tệp có mặt cắt thiết kế, cả 5 đều không ghi dải nào là làn hay lề.
- Vì vậy chỉ hiện số liệu cạnh biểu mẫu khai mặt cắt (CCR-013), không tự điền.
- Cả 5 tệp đọc ra số hợp lý, gồm tệp dùng feet và tệp có nhiều lớp móng. Chưa đối chiếu với bản vẽ gốc của các tệp đó.
- Test bắt được lỗi xếp thứ tự lớp khi mọi lớp nằm thấp hơn tim.
- Thử đột biến lộ thêm lỗi tại bó vỉa: hai điểm cùng khoảng cách làm lệch độ dốc dải bên cạnh. Đã sửa và có test.
