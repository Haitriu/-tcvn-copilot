# Nhật ký Duet · 25/12/2026 · dựng cầu vượt từ một câu

- Người dùng gửi video CineCAD AI và nhờ học vào hệ thống. Đã xem lời thoại, hình và trang giới thiệu; không tải bộ cài.
- Thêm ô "Dựng cầu vượt từ một câu" ở đầu mục Duyệt bản vẽ (CCR-015).
- Test chạy trọn từ câu tới tuyến, luật và cầu với mọi tốc độ thiết kế. E2E chạy khổ máy tính và iPhone 13 giả lập.
- Tìm ra khi viết test: với tốc độ 80 và 100 km/h, bước nâng đỉnh cầu tăng vô hạn khi dốc còn quá lớn; giờ kéo dài đoạn dốc trước.
- CI bắt được khe hở: vừa sửa số thì dấu xác nhận cũ còn hiệu lực trong chốc lát. Giờ dấu xác nhận gắn với đúng bộ số đã xem.
- Tuyến có chỗ ngoặt: tự chọn bán kính theo chỗ trống và bộ luật, báo lỗi ngay cạnh bản đồ khi không vừa.
- Tìm địa điểm theo tên trên bản đồ (OpenStreetMap Nominatim), điền sẵn tên đã nói trong câu. Bài kiểm dùng dữ liệu giả lập.
- Thử với dịch vụ thật: "Nguyễn Trãi" ra tận Hải Dương nên tự thêm "đường"; Láng gặp Nguyễn Trãi ra đúng Ngã Tư Sở.
- Siêu cao cho đường cong nhỏ trong bản nháp: người dùng nhập, không tự chọn. Tĩnh không tính theo mép thấp của dầm khi mặt đường nghiêng; test đo trên mặt cắt thật của bản mặt cầu.
