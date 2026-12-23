# Đưa hệ thống lên web

Sau khi làm xong, người dùng chỉ mở trang web trên máy tính hoặc điện thoại, đăng ký hoặc bấm nút Google là dùng được. Họ không phải cài gì và không cần có gói AI.

## Bạn cần chuẩn bị

1. **Máy chủ** Ubuntu có [Docker](https://docs.docker.com/engine/install/), mở cổng 80 và 443. Nên từ 4 GB RAM.
2. **Tên miền** đã trỏ (bản ghi A) về địa chỉ IP của máy chủ.
3. **API key** tạo ở [Anthropic Console](https://platform.claude.com/). Đặt luôn giới hạn chi tiêu tại đó, đây là chốt chặn cuối cùng.
4. **Nút Google** (tùy chọn): tạo OAuth Client loại *Web application* ở [Google Cloud](https://console.cloud.google.com/apis/credentials), điền `https://tên-miền-của-bạn` vào *Authorized JavaScript origins*, rồi chép Client ID.

## Chạy

Trên máy chủ, trong thư mục dự án:

```bash
bash trien-khai.sh
```

Lệnh hỏi các mục ở trên, tự xin chứng chỉ HTTPS, tạo tài khoản quản trị (mật khẩu chỉ hiện một lần) và nạp văn bản pháp luật. Gõ `c` khi được hỏi để bắt đầu dùng kho văn bản.

Muốn cập nhật bản mới, chạy `git pull` rồi chạy lại lệnh trên. Dữ liệu và mật khẩu được giữ nguyên. Tệp `.env` chứa khoá bí mật: giữ lại một bản ở nơi an toàn và không gửi cho ai.

## Tiền AI

- Mỗi người mặc định dùng tối đa khoảng 0,5 USD một tháng, cả hệ thống 20 USD. Sửa `AI_USER_MONTHLY_USD` và `AI_TOTAL_MONTHLY_USD` trong `.env` rồi chạy lại lệnh.
- Hết hạn mức thì Hỏi đáp vẫn đưa ra điều khoản, chỉ không tự viết câu trả lời.
- Đây là số ước tính. Hoá đơn của Anthropic mới là số đúng. Quản trị viên xem ở mục **Kết nối AI**.

## Dữ liệu của người dùng

Mỗi người chỉ thấy dự án và hồ sơ của mình. Quản trị viên thấy tất cả. Nội dung hỏi và hồ sơ không đánh dấu mật được gửi tới Anthropic; bạn cần báo điều này cho người dùng.

## Chưa có

- Lấy lại mật khẩu, và xác minh email cho người đăng ký bằng mật khẩu.
- Giới hạn dung lượng lưu của từng người. Theo dõi ổ đĩa của máy chủ.
- Sao lưu tự động.
- Hệ thống chưa chạy trên máy chủ thật lần nào; mới kiểm bằng Docker trong CI.
