# Nhật ký Duet · 26/12/2026 · Sửa khai báo dự án

- Thêm `PUT /drawing/projects/{id}/settings` và mục "Sửa thông tin đường" trên trang dự án (CCR-027). Lưu xong thì tự kiểm lại.
- Kết quả tính theo khai báo cũ không còn được trả về (409). Mở dự án gặp trường hợp này thì hệ thống tự kiểm lại.
- Cầu đã khai và phương án đã áp dụng theo tốc độ mới, nên tầm nhìn dừng xe cũng đổi theo.
- Thử bằng test API và E2E `sua-khai-bao.cjs` trên khung iPhone 13 giả lập, gồm trường hợp lưu được nhưng kiểm lại hỏng.
- Chưa có: lịch sử các lần sửa, đổi tên và hệ tọa độ.
