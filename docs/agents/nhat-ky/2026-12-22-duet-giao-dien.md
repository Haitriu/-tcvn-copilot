# Nhật ký Duet · Giao diện quy trình (22/12/2026)

- Trang kết quả gồm bản đồ bên trái và bảng công cụ theo thẻ bên phải: Kiểm tiêu chuẩn, Phương án, Đặt cầu, Giao cắt.
- G5: áp dụng phương án tạo phiên bản bản vẽ mới (`POST …/variants/apply`), máy chủ tính lại phương án thay vì nhận hình học từ trình duyệt. Quay lại phiên bản cũ bằng `POST …/revisions/{id}/restore`. Pipeline nhận thêm đầu vào `road_model`.
- Chọn được loại đường khi tạo dự án. Trước đó mọi dự án bị gán cứng "cao tốc", nên đường đô thị bị kiểm bằng sai bộ luật. Đường đô thị chưa có bộ luật thì kết quả là "Chưa kiểm được luật nào".
- Sửa: danh sách vi phạm rỗng từng hiện khung xanh kể cả khi không luật nào chạy. Giờ phân biệt "chưa có phát hiện" và "chưa kiểm được".
- Sửa `Dockerfile.api`: image thiếu `rules/` và `samples/drawing/`, nên bản Docker chạy được nhưng mọi lần kiểm bản vẽ hỏng. `compose-smoke.sh` giờ kiểm một bản vẽ thật qua nginx, Postgres và worker thay vì chỉ hỏi `/health`.
- Sửa nạp PDF dài: nhả bộ nhớ từng trang (trước đó khoảng 7 MB mỗi trang có bảng, phụ lục 403 trang làm worker chết mã 137).
- G3-07 (phần hiệu lực): `GET …/legal` đọc chữ trong DXF (kể cả khung tên dạng block lồng nhau), LandXML, PDF, tra hiệu lực từng văn bản được ghi và cả những tiêu chuẩn bộ luật đang dựa vào. Có thẻ "Pháp lý" và trang tính trong phiếu Excel. Không kết luận hồ sơ hợp pháp.
