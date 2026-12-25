# Nhật ký Duet · 26/12/2026 · Hỏi đáp tìm đúng điều khoản hơn

- Kho 14 văn bản làm việc tìm khó hơn: 25/124 câu mẫu không ra đúng khoản, phần lớn ra đúng điều nhưng sai khoản, hoặc Luật Đường bộ bản gốc và bản hợp nhất chiếm hai chỗ.
- Thêm hạng thứ ba: BM25 trên cả điều chứa đoạn. Khoản trùng ở hai văn bản chỉ giữ một, ưu tiên bản không kèm cảnh báo sửa đổi tại ngày hỏi.
- Đã thử nhưng không dùng: so cả dấu tiếng Việt, bỏ từ để hỏi. Hai cách này hơn trên bộ câu cũ nhưng kém trên 40 câu mới, và chữ quét hay sai dấu.
- 40 câu mới soạn từ các khoản bốc ngẫu nhiên, trước khi chọn cách làm: 32 đúng trước, 34 đúng sau. Bộ cũ: 99 lên 103/124. Mức tăng nhỏ và câu do Duet tự soạn.
- Tách từ mỗi dòng một lần nên dựng bộ tìm nhanh hơn: 1,6 xuống 1,1 giây.
- Muốn tiến xa hơn cần mô hình hiểu nghĩa. Mã đã có chỗ cắm (`Embedder`), nhưng trọng số nằm trên huggingface.co, phiên này chưa được phép vào.
