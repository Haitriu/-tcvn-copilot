# Nhật ký Duet · 26/12/2026 · Nạp Luật Đầu tư công từ bản quét

- Bộ đọc bản quét tách chú thích theo vạch kẻ ngắn in ở lề trái (`footnotes` trong `nguon.json`), và bỏ chỉ số chú thích đọc sai cạnh số điều, số khoản.
- 80 đầu dòng đọc sai được chép lại từ ảnh trang (`misreads`); lỗi dấu hay gặp nằm trong `chu-doc-sai-luat-dau-tu-cong.json`, lập bằng cách so với bản chữ của ba luật khác. Duet tự soi, chưa có người thứ hai xem.
- Số điều và số khoản liền mạch từ Điều 1 tới Điều 103. Con số trong Điều 1 đến 62 đã so với bản chữ gốc 58/2024/QH15; chỗ lệch đáng ngờ đã soi ảnh. Từ Điều 63 không có bản chữ để so.
- Khoản chèn thêm như "2a", "14a" có nhãn riêng. Trước đây khoản 2a Điều 69 Luật PPP (mức 70%) bị trích là khoản 2 (mức 50%).
- Nạp lại cả 14 văn bản từ đầu bằng `python -m app.ingest.official`: 5 phút 18 giây trên 4 lõi, 5.312 đoạn.
- Đo: 99/124 câu đúng trong 5 kết quả đầu. 92 câu cũ: 78. Ba luật nạp trước: 15/24. Đầu tư công: 6/8.
- Một câu trong 124 câu (vốn nhà nước trong PPP) bị nhắc nhầm là ngoài phạm vi.
- Kho đã nạp trước đó không tự đổi nhãn khoản; cần tạo máy mới hoặc nạp lại.
