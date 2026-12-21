# G2-01A: Diễn tập tiếp nhận và lập đáp án

Đây là hai văn bản giả tự tạo, không phải hồ sơ thiết kế, không chứa ngưỡng tiêu
chuẩn và không đưa vào bộ nhập hồ sơ của hệ thống. Hai tệp `raw/` được phát hành
theo CC0-1.0. Nhánh `acceptance` dưới đây chỉ minh họa cách chia tập, không
phải tập nghiệm thu kín: đáp án mẫu này nằm công khai ngay trong kho.

| Hồ sơ | Tập minh họa | Điều cần phát hiện |
|---|---|---|
| A, r1 | Phát triển | Không có bề rộng ở bất kỳ dòng nào |
| B, r1 | Nghiệm thu giả | Hai giá trị khác nhau cho cùng một làn; giữ cả hai, không chọn thay kỹ sư |

`manifest.json` là danh mục gửi cùng dữ liệu. `answer-key/expected.json` là đáp
án tách riêng; định vị theo dòng vì đầu vào là văn bản. Trạng thái `absent` cần
phạm vi đã đọc đầy đủ; `ambiguous` cần giữ từng giá trị, đơn vị và trích dẫn;
`present` (dành cho đợt sau) cần nguồn đọc được và giá trị đối chiếu. Định dạng
này chỉ dành cho diễn tập, không phải hợp đồng API hoặc kết luận đạt/không đạt.

## Trước khi nhận 30 hồ sơ thật

1. Kiểm văn bản cho phép sử dụng, phạm vi chia sẻ, người quản lý và nơi lưu.
   Không nhận hồ sơ thiếu quyền qua kho Git công khai; chỉ chuyển bản đã ẩn
   danh đúng phạm vi. Lưu mã tham chiếu bằng chứng quyền ở nơi hạn chế truy cập.
2. Chốt mã dự án và tập dữ liệu trước khi giao đáp án. Mọi phiên bản, bản quét
   và bản sao cùng dự án ở cùng tập; kiểm trùng giữa các tập. Giữ đáp án
   nghiệm thu khỏi người tinh chỉnh cho tới khi khóa phiên bản phần mềm.
3. Ghi nguồn, quyền, giờ nhận kèm múi giờ và SHA-256 cho byte nhận nguyên trạng
   của bản được phép. Không ghi đè: bản sửa hoặc chuẩn hóa có mã đợt mới.
4. Kỹ sư lập đáp án trước khi nhìn kết quả công cụ: mã hồ sơ và phiên bản,
   trường, giá trị gốc/chuẩn hóa và đơn vị, trang hoặc lớp kèm vùng, trạng thái,
   người lập và ngày. Nếu thiếu hoặc mâu thuẫn, không điền dự đoán.
5. Kiểm chéo quyền, mã băm, trùng dự án và định vị nguồn trước khi khóa danh
   mục. Hai mẫu giả không được tính vào mốc 30 hồ sơ thật.

Kiểm ngoại tuyến từ gốc repo:
`PYTHONPATH=backend uv run pytest -q backend/tests/test_drawing_g201_intake.py`.
