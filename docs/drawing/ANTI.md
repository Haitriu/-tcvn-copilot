# Phân công Duyệt Đường Drawing từ 15/12/2026

Codex điều phối chính, viết mã, kiểm thử, kiểm tra nguồn và tích hợp. Anti (Antigravity) phụ trách thu thập và chuẩn hóa. Ghi kết quả mỗi đợt vào data/drawing/anti/STATUS.md để Codex nghiệm thu.

Ưu tiên tìm hai PDF vector bản vẽ đường có quyền sử dụng và bảng đối chiếu khung tên, cấp đường, yếu tố cong cho T11. Tiếp theo là LandXML, DXF, IFC, DEM, ranh giới, giao thông, thủy hệ và tài liệu gốc cho sáu mâu thuẫn trong research/thresholds-raw.md. Mở rộng theo nhiều địa bàn, cấp đường và trường hợp lỗi. Ghi rõ phạm vi thiếu. Tuân thủ AGENTS.md, chỉ dùng nguồn cục bộ được phép, không đưa hồ sơ mật vào kho.

Mỗi lô mới có mã riêng. Trong data/drawing/anti/ lưu nguyên byte đầu vào tại raw/<lô>/, kết quả tại normalized/<lô>/. Không ghi đè. Kèm manifest.csv trong thư mục chuẩn hóa với các cột raw_path,raw_sha256,normalized_path,normalized_sha256,source,license,received_at,transform,records,status. Đường dẫn tính từ thư mục anti. Từng bản ghi cần có mã nguồn và vị trí gốc (trang, bảng, dòng hoặc chỉ số đối tượng), đơn vị và CRS nếu có. Giữ riêng dữ liệu mẫu, nguồn thứ cấp và nguồn gốc. Đánh dấu needs_review khi thiếu căn cứ. Không tự duyệt ngưỡng, không sửa rule hoặc code. Báo số nguồn riêng biệt, bản ghi, trùng lặp và lỗi.

## Điều phối trực tiếp

Từ thư mục dự án chạy `bash docs/drawing/run-anti.sh` để giao một đợt cho Antigravity. Codex kiểm tra từng lô bằng `.venv/bin/python backend/app/drawing/archive.py verify MA_LO`. Lệnh này đối chiếu SHA-256 và cộng số bản ghi khai báo. Codex vẫn cần kiểm tra nội dung, quyền sử dụng và số dòng thực tế trước khi tích hợp.

Lô demo-20261215 do Codex tạo minh họa định dạng. Tạo lại từ các mẫu có sẵn với mã lô mới bằng `.venv/bin/python backend/app/drawing/archive.py build MA_LO`. Mở normalized/MA_LO/comparison.xlsx trong kho để tra chỉ số đối tượng hoặc số dòng nguồn. Cột received_at ghi lúc nhập kho. Kho data/ nằm ngoài Git, cần sao lưu cả hai thư mục cùng nhau.

## Đợt bổ sung 16/12/2026

Ưu tiên theo yêu cầu mới của người dùng. Quét nguồn công khai được phép thu thập về Luật Xây dựng, Luật Đường bộ, hướng dẫn thi hành, quy chuẩn xây dựng, đường cao tốc, cầu vượt, cầu đường bộ, thiết kế nút giao khác mức. Dùng raw/sources-20261216/links.json làm danh mục khởi đầu. Thực hiện thu thập trực tuyến ở môi trường có quyền truy cập nguồn, giữ quy định ngoại tuyến cho code và test. Chỉ tải bản cho phép sử dụng. Với bản hạn chế, giữ liên kết và thông tin thư mục. Kiểm tra văn bản sửa đổi, thay thế, chuyển tiếp, phạm vi và mốc hiệu lực. Đối chiếu sáu nhóm mâu thuẫn. Thu thập thêm tài liệu kỹ thuật, giáo trình được phép, mặt cắt, trắc dọc, tĩnh không, sơ đồ nhịp và ảnh mẫu có điểm khống chế. Không tự suy diễn ngưỡng.

Mỗi nguồn có tệp raw riêng nếu được phép, mã băm, URL, ngày nhận và quyền sử dụng. Bản chuẩn hóa tách từng điều, bảng, trang, hình, trường đo và đơn vị có định vị nguồn. Không trộn tài liệu học thuật với căn cứ pháp lý. Ghi rõ số file đủ nội dung, số chỉ có metadata và số chờ xác minh. Chỉ ghi lô mới.

Chạy `bash docs/drawing/run-anti.sh` từ máy được phép truy cập mạng để khởi động một lượt. Script gọi collect_sources.py trước Anti để thử tải 6 tệp đính kèm công khai trong official-pdfs.json, không gửi hồ sơ thiết kế đi. Kiểm tra lỗi từng lô ở normalized/vanban-*/errors.json và các trang needs_ocr. Dùng `verify` cho lô có dữ liệu. Tra cứu theo trang ở mục Duyệt bản vẽ. Đây là kho tham khảo riêng, chưa kích hoạt quy tắc pháp lý. Không chạy đồng thời nhiều đợt.
