# 2026-12-22: sửa bộ đọc DXF và PDF

- DXF: cung không tiếp tuyến được đặt đúng nét vẽ bằng một Line 0 m đặt lại gốc và hướng, kèm cảnh báo góc gãy và lý trình; chuỗi dây cung không khớp clothoid giữ nguyên từng dây. Tọa độ ngoài vùng của hệ dự án (nghi milimét, đổi chỗ X và Y) có cảnh báo, không tự đổi. Gom nét và đọc nhiều lớp chạy gần tuyến tính.
- PDF: đọc trong tiến trình con có hạn 10 giây và khoảng 450 MB, bỏ nét trùng, đi qua nút dày trong thời gian tuyến tính.
