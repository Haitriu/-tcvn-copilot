# Dùng hệ thống bằng điện thoại

Hệ thống chạy trên máy của GitHub (GitHub Codespaces) bằng tài khoản GitHub của bạn. Không cần máy tính, không cần cài gì.

## Lần đầu, khoảng 3 đến 5 phút

1. Mở liên kết này bằng Chrome hoặc Safari: **[Tạo máy chạy hệ thống](https://codespaces.new/Haitriu/-tcvn-copilot?quickstart=1)**. Đăng nhập GitHub nếu được hỏi.
2. Bấm nút xanh **Create new codespace** (hoặc **Resume this codespace** nếu đã tạo trước đó).
3. Một trang có nhiều ô chữ nhỏ hiện ra. Chờ tới khi phần dưới hiện **ĐÃ SẴN SÀNG**, rồi chạm vào địa chỉ `https://….app.github.dev`. Nếu trình duyệt hỏi mở cửa sổ mới thì cho phép.
4. GitHub có thể hỏi có tiếp tục không, bấm **Continue**. Đăng nhập bằng tài khoản `demo` và mật khẩu in ngay dưới địa chỉ.

**Không thấy ĐÃ SẴN SÀNG?** Chạm vào ô dưới cùng (Terminal), gõ lệnh này rồi Enter. Lệnh tự cài phần còn thiếu, mở hệ thống và in địa chỉ. Chạy lại lúc nào cũng được:

```bash
git pull; bash .devcontainer/dia-chi.sh
```

## Dùng thử

- **Duyệt bản vẽ**, bấm **Mở mẫu** ở mẫu cầu vượt: một ngón để xoay, hai ngón để dịch và thu phóng.
- **Mở Xưởng 3D** (sau khi mở mẫu): chạm một bộ phận để sửa số đo, kéo chấm cam để dời mép nhịp, hoặc gõ câu như `nhịp 3 dài 55 m`. Xem thêm hướng dẫn ở [XUONG_3D.md](XUONG_3D.md).
- **Chỉ mục & Eval**, bấm **Dùng kho văn bản này** một lần, sau đó mục **Hỏi đáp** tra được Luật Đường bộ, Luật Xây dựng 2025, Luật Đất đai và Luật Đấu thầu (bản đang áp dụng và bản mới từ năm 2027), Luật PPP, Luật Đầu tư công, hai nghị định hướng dẫn, thông tư về cấp công trình, quy chuẩn đường đô thị, thoát nước, chiếu sáng và quy chuẩn đường cao tốc.
- Bản vẽ của bạn: tải tệp LandXML, DXF, IFC 4.3 hoặc PDF từ bộ nhớ điện thoại.

## Những lần sau

Mở [github.com/codespaces](https://github.com/codespaces), chạm vào máy đã tạo. Dữ liệu và mật khẩu vẫn còn. Mỗi lần bật, hệ thống tự lấy bản mới nhất.

## Cần biết

- **Miễn phí trong hạn mức.** Tài khoản GitHub cá nhân miễn phí có [120 giờ-lõi mỗi tháng](https://docs.github.com/en/billing/concepts/product-billing/github-codespaces), tức khoảng 60 giờ với máy 2 lõi. Chưa khai báo cách thanh toán thì hết hạn mức chỉ bị dừng, không mất tiền.
- **Máy tự tắt** sau khoảng 30 phút không dùng. Muốn tiết kiệm thì tắt tay: ở trang github.com/codespaces, bấm **…** rồi **Stop codespace**.
- **Máy bị xóa sau 30 ngày không mở**, kèm toàn bộ dự án trong đó. Hãy tải báo cáo và tệp quan trọng về, hoặc bấm **…** rồi chọn **Keep codespace**.
- **Chỉ mình bạn mở được địa chỉ**, vì GitHub kiểm tài khoản của bạn. Người khác muốn thử thì tự tạo máy của họ bằng liên kết ở bước 1. Mở cho nhiều người dùng chung thì cần máy chủ, xem [TRIEN_KHAI.md](TRIEN_KHAI.md).
- Đây là bản chạy thử. Kết quả kiểm chưa dùng để kết luận thiết kế đạt hay vi phạm.
