# Nhật ký Duet · 23/12/2026 · Mở cho người dùng ngoài

- Chủ dự án muốn người dùng chỉ bấm đăng nhập là dùng được, cả trên điện thoại, không cài gì.
- Nút đăng nhập bằng gói Claude không được phép nếu chưa có duyệt của Anthropic; nút ChatGPT chờ OpenAI duyệt. Vì vậy hệ thống dùng API key của chủ dự án, có hạn mức theo người và theo tháng.
- Trước khi mở phải tách dữ liệu: trước đây ai đăng nhập cũng xem được mọi dự án, hồ sơ và tác vụ. Chế độ nhóm nội bộ (mặc định) giữ nguyên hành vi cũ.
- Sửa kèm: rà soát lại đúng một tệp từng xoá bản nạp cũ mà phiên rà soát trước đang trỏ tới.
- Sửa kèm: lượt gọi Claude qua API nay chừa chỗ cho phần suy nghĩ, để câu trả lời không bị cắt.
- Chưa thử: Google thật, API key thật, máy chủ thật.

## Vận hành

- Thêm đổi và đặt lại mật khẩu, giới hạn 500 MB mỗi người, sao lưu hằng ngày và `khoi-phuc.sh`.
- `trien-khai.sh` không có tên miền thì dùng đường dẫn tạm của Cloudflare. Phần lấy địa chỉ mới thử bằng Docker giả lập.
- Đã thử sao lưu và khôi phục trên Postgres 16 thật: khôi phục đủ dữ liệu, từ chối bản hỏng trước khi xoá, không để lại bản dở khi `pg_dump` lỗi. CI lặp lại phần khôi phục trên cả cụm.
