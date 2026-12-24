# Nhật ký Duet · 24/12/2026 · Số hiệu văn bản (#114)

- Khung quốc hiệu của tệp PDF bị nhận là bảng, nên dòng `Số: 32/2026/TT-BXD` không được đọc, và hệ thống lấy số nghị định được nhắc trong tên thông tư.
- Nay chỉ nhận số có nhãn "Số:" (cả trong ô bảng), số đứng riêng một dòng, hoặc số TCVN, QCVN ở bìa. Không lấy số sau chữ "Căn cứ" hay trong tên gọi.
- Không thấy, hoặc thấy nhiều số khác nhau, thì để trống và báo. Ô **Số hiệu** mới trên trang Kho văn bản cho người nạp tự ghi.
- Thử trên 12 PDF chính thức: 32/2026/TT-BXD đọc đúng; ba tệp có số đọc như cũ; ba bản quét vẫn cần ghi tay; năm tệp trước đây bị gán số của luật khác (văn bản hợp nhất, dự thảo chưa đánh số) nay để trống.
- Văn bản đã nạp trước đây không tự sửa: cần nạp lại. Kho chính thức (`nap-phap-ly.sh`) ghi số hiệu sẵn nên không bị lỗi này.
