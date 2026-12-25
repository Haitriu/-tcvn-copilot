# Duet, 25/12/2026: bán kính cho tuyến tự vẽ

- Mỗi đỉnh giữa của tuyến tự vẽ nhập được bán kính và chuyển tiếp (CCR-008). Dùng lại phần giải tiếp tuyến của mục Phương án.
- Bản đồ vẽ trước đường cong và đánh số đỉnh. Hình xem trước lệch máy chủ dưới 1 mm trên tuyến thử có một cung kèm chuyển tiếp và một cung tròn.
- Mẫu cầu vượt có thêm bán kính giả định 600 m tại nút, nên đo được tầm nhìn trên bình đồ.
- Đáp án test tính tay: tiếp tuyến 57,735 m, cung 104,720 m, phân cự 15,470 m với R = 100 m và góc 60°. Năm thử đột biến đều bị bắt.
- CI lộ ra lỗi có sẵn: tờ bình đồ 2D CAD không vẽ được cầu, mép đường và dấu cắt khi tuyến có cung hoặc clothoid. Đã sửa `gridPoint` để đi qua đường cong; so với máy chủ lệch dưới 0,2 mm trên tuyến tự vẽ và 2 mm trên mẫu cao tốc 5 km.
