# Nhật ký Duet · 26/12/2026 · Số làn và dải phân cách theo cấp đường

- Thêm `Project.street`, luật `X-COUNT-DT` và `X-MEDIAN-DT` (CCR-026). Trị số so với bản chép tay từ ảnh trang và với Bảng 3 đã chép trong `data/phap-ly`.
- Form tạo dự án đô thị có ô "Cấp đường", chỉ liệt kê loại có ghi tốc độ đang chọn; đổi sang tốc độ không hợp thì phải chọn lại.
- Phát hiện khi kiểm khung 390 px: các ô ở form tạo dự án thấp hơn 44 px. Đã sửa cho cả form.
- `grade._lanes` và luật mới dùng chung `TypicalSection.lanes()`.
