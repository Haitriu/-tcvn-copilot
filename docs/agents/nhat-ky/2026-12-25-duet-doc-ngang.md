# Nhật ký Duet · 25/12/2026 · dốc ngang, lề, dải phân cách cho tuyến tự vẽ

- Biểu mẫu Tự vẽ và Dò ảnh có thêm ba ô không bắt buộc (CCR-014). Để trống thì luật tương ứng vẫn báo thiếu dữ liệu.
- Mã mặt cắt dùng chung với phần khai thêm (CCR-012), nằm ở `app/drawing/section_input.py`.
- Bản vẽ DXF xuất ra có mép dải phân cách và đặt mép làn đúng khi có dải phân cách.
- Luật siêu cao từng coi mặt đường hai mái (hai bên cùng dốc) là có siêu cao. Đã sửa cách nhận biết, không đổi ngưỡng.
- Bình đồ PDF có thêm cùng ba ô này.
