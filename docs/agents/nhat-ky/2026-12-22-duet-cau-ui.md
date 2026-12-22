# Nhật ký Duet · S2 khai báo cầu (22/12/2026)

- Tuyến tự vẽ nhận đỉnh trắc dọc; `POST /drawing/projects/{id}/infra/bridge` dựng cầu từ biểu mẫu trên tuyến hiện hành và đặt luôn đúng chỗ; giao diện `BridgeForm`, tải IFC 4.3, mở lại dự án thấy lại cầu, báo khi tuyến đã đổi. E2E `flyover.cjs`.
- Sửa khi xem ảnh: GLB theo Bắc lưới chiếu nên lệch Bắc thật khoảng 0,3° ở Hà Nội (hơn 2 m sau 500 m), nay trình xem xoay theo `X-Grid-Convergence`. Bộ dựng cầu lấy mẫu cả tại đỉnh bình đồ và đỉnh trắc dọc nên không cắt góc. Có cao độ nền thì mặt bản đồ đặt đúng cao độ đó, và mái đất trong đoạn cầu được bỏ khi hiển thị.
- Còn lại: nền phẳng giả định, tuyến nào không có trắc dọc hoặc mặt cắt thì chưa khai báo cầu được, mỗi dự án một cầu, IFC vẫn chỉ có tham số tuyến.
