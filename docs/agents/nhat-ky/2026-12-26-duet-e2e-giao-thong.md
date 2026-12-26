# Nhật ký Duet · 26/12/2026 · Bài kiểm giao thông đọc trang quá sớm

- CI trên `main` (6e97b2a) đỏ ở Workflow E2E: `traffic.cjs` đọc danh sách lỗi ngay khi phản hồi 422 về, trước khi trang vẽ xong. Trang không sai.
- Tái hiện được bằng cách làm mọi phản hồi chậm thêm 0,4 giây.
- Bài kiểm giờ chờ nút trở lại tên cũ rồi mới đọc, ở mọi lần chạy ước tính và tìm hướng cầu. Bản làm chậm và bản thường đều đạt.
