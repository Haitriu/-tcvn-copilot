# Nhật ký Duet · báo cáo kiểm tra sơ bộ (22/12/2026)

- `GET /drawing/projects/{id}/report.html` (`report_html.py`): một tệp HTML tự chứa để in A4, đọc kết quả đã lưu; nút "Xem báo cáo" trên trang; E2E `report.cjs`.
- Trang mở từ blob nên header của máy chủ không còn tác dụng, vì vậy chính sách CSP được khai cả trong thẻ meta của tệp.
- Còn lại: kết quả giao cắt chưa lưu trên máy chủ nên báo cáo ghi "chưa kiểm". Luật G-ROW thiếu lớp ranh giới vẫn được `evaluate` ghi `pass`; báo cáo hiện là "Kiểm chưa đầy đủ", nên sửa ở bộ kiểm.
