# Nhật ký Duet · 24/12/2026 · QA-PDF-02 (#112)

- Bộ đọc PDF từng nhận ngày duyệt `1/2024` thành tỉ lệ 1:2024. Có hai đường gây lỗi: ngày đứng riêng, và chữ `NO SCALE` ghép với ngày ở dòng dưới.
- Nay tháng và năm không còn là tỉ lệ (trừ 1/2000, là tỉ lệ thông dụng). Trang ghi `NO SCALE`, `NOT TO SCALE`, `N.T.S` hoặc "không theo tỉ lệ" thì không lấy số đứng riêng, và có cảnh báo.
- `DO NOT SCALE` chỉ dặn đừng đo trên giấy nên không tính. Tỉ lệ ghi rõ như `SCALE 1:1000` vẫn đọc như cũ.
- Test dùng PDF tự sinh. Ba tệp FHWA trong issue chưa chạy lại ở đây vì mạng của phiên không mở tới trang đó.
