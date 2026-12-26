# Nhật ký Duet · 26/12/2026 · Phông chữ tiếng Việt cũ

- `app/drawing/viet_fonts.py` đổi chữ TCVN3 (`.Vn…`) và VNI sang Unicode, theo tên phông, không đoán theo nội dung.
- Dùng khi đọc bình đồ, trắc dọc, mặt cắt PDF và khi tìm văn bản viện dẫn trong PDF, DXF.
- Bảng TCVN3 khớp bảng TCVN5712-1 của glibc. Bảng VNI soạn theo quy tắc ghép dấu, mới đối chiếu bằng các từ mẫu.
- PDF trả chữ "ư" kiểu cũ thành dấu gạch; chỉ khôi phục khi ghép thành âm tiết, nên "A-A", "NĐ-CP" giữ nguyên.
- Chưa có: phông SHX, phông đã bị đổi tên khi in, hồ sơ Word dùng `.VnTime` ở mục Rà soát. Chưa thử bản vẽ thật.
