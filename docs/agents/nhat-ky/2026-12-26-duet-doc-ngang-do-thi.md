# Nhật ký Duet · 26/12/2026 · Hai luật đường đô thị còn thiếu

- Đọc lại ảnh trang 49 đến 55 của QCVN 07-4:2023/BXD. Thêm `V-GCURVE-DT` (Bảng 2) và `X-FALL-DT` (Bảng 5), thêm `Project.surface` (CCR-025).
- Trị số được so hai lần trong test: với bản chép tay từ ảnh trang và với bảng đã chép ở `data/phap-ly/bang-qcvn-07-4.json`.
- Test bắt được một lỗi của bản đầu: dốc của đoạn ngay trước cung bị tính vào cung khi chỗ đổi dốc trùng đầu cung.
- Giao diện: ô "Loại mặt đường" ở form tạo dự án đô thị và ở bảng số liệu của câu lệnh dựng cầu vượt, mặc định "Chưa rõ".
- Mẫu cầu vượt Ngã Tư Sở khai mặt bê tông nhưng chưa khai dốc ngang, nên `X-FALL-DT` báo thiếu dữ liệu.
