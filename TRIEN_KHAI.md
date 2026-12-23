# Đưa hệ thống lên web

Sau khi làm xong, người dùng chỉ mở trang web trên máy tính hoặc điện thoại, đăng ký hoặc bấm nút Google là dùng được. Họ không phải cài gì và không cần có gói AI.

## Dùng thử ngay, chưa cần máy chủ và tên miền

Trên máy tính của bạn, cài [Docker](https://docs.docker.com/get-started/get-docker/) (dùng WSL2 thì bật Docker Desktop cho WSL2), rồi chạy trong thư mục dự án:

```bash
bash trien-khai.sh
```

Khi được hỏi tên miền, nhấn Enter. Lệnh in ra một địa chỉ `https://….trycloudflare.com` mở được trên điện thoại, và mật khẩu của tài khoản quản trị.

- Cloudflare cấp địa chỉ này miễn phí, không cần tài khoản, nhưng chỉ để thử: không cam kết luôn chạy.
- Địa chỉ chỉ dùng được khi máy bạn đang bật, và đổi mỗi lần khởi động lại. Chạy lại lệnh trên để xem địa chỉ mới.
- Ai có địa chỉ đều đăng ký được, nên chỉ gửi cho người bạn tin.
- Bỏ trống API key thì mọi thứ vẫn chạy, chỉ thiếu phần AI viết câu trả lời.

Bản thử này tách khỏi bản mở bằng `bat-drawing.sh`, nên không có các dự án cũ của bạn. Khi có tên miền, điền `DOMAIN=` trong `.env` rồi chạy lại lệnh.

## Chạy thật: bạn cần chuẩn bị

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

Mỗi người lưu tối đa 500 MB (`USER_STORAGE_MB`). Hết dung lượng thì vẫn xem được, chỉ không thêm mới.

## Mật khẩu

- Người dùng tự đổi ở mục **Tài khoản**. Ai quên thì quản trị viên bấm **Đặt lại mật khẩu** ở cùng mục đó.
- Chính bạn quên mật khẩu quản trị thì chạy trên máy chủ:

```bash
docker compose exec api python -m app.auth.reset_password --username admin
```

## Sao lưu

Hệ thống tự sao lưu mỗi ngày vào thư mục `sao-luu/`, giữ 3 bản mới nhất (`BACKUP_KEEP`). Thư mục này nằm cùng ổ đĩa với hệ thống, nên hãy chép định kỳ sang nơi khác. Bản sao chứa toàn bộ dữ liệu người dùng, cần giữ kín.

Để quay về một bản cũ (chạy không kèm tên để xem danh sách):

```bash
bash khoi-phuc.sh 20261223-030000
```

## Chưa có

- Tự lấy lại mật khẩu qua email. Người dùng phải nhờ quản trị viên đặt lại.
- Xoá dự án. Người dùng hết dung lượng thì tăng `USER_STORAGE_MB` trong `.env`.
- Hệ thống chưa chạy trên máy chủ thật lần nào; mới kiểm bằng Docker trong CI.
