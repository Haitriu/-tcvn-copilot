# Nhật ký Duet · 26/12/2026 · Phông cũ trong hồ sơ Word và PDF

- `ingest/extract.py` đổi chữ TCVN3, VNI sang Unicode khi đọc DOCX và PDF. Dùng chung cho Rà soát, Kho văn bản và tài liệu kỹ thuật.
- Word: phông lấy theo thứ tự cụm chữ, kiểu ký tự, kiểu đoạn, mặc định của tệp. Đoạn trộn phông cũ và mới đổi riêng từng phần.
- PDF: pdfminer đọc chữ "ư" kiểu cũ thành dấu cách, nay giữ được. Dấu VNI rời được ghép vào chữ đứng trước.
- Chưa có: tệp `.doc` cũ, phông khai trong kiểu bảng. Văn bản đã nạp trước đây phải nạp lại. Chưa thử hồ sơ thật.
