# Nhật ký Duet · 26/12/2026 · Từ hướng cầu ở Giao thông sang bản dựng 3D

- Mỗi hướng hai chiều trong danh sách "Nên làm cầu vượt ở hướng nào?" có nút "Dựng 3D": mở bản nháp cầu vượt mang tên hướng đó ở Duyệt bản vẽ.
- Không số nào chuyển sang được coi là thiết kế. Tốc độ tự do và năng lực chỉ được nhắc lại, số làn và tốc độ thiết kế do người dùng chọn.
- Chọn tĩnh không xong thì biết cầu và hai dốc cần dài bao nhiêu. Lệch quá 5% so với số bên Giao thông thì mời ghi lại để tính tiếp. Với ví dụ, 300 m thành 454 m.
- Cầu một chiều chưa dựng được vì phần dựng chỉ có mặt cắt hai chiều. Vị trí trên bản đồ vẫn do người dùng chạm, vì trang Giao thông không biết tọa độ.
- Bài kiểm máy chủ `test_timeout_stops_child_processes_too` làm `main` đỏ sau PR #156 do đọc `/proc` đúng lúc tiến trình biến mất. Đã sửa ở PR #157.
