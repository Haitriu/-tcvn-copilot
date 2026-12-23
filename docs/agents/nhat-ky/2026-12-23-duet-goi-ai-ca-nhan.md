# Nhật ký Duet · 23/12/2026 · Gói AI cá nhân

- Chủ dự án yêu cầu hệ thống dùng model và hạn mức của gói cá nhân, theo kiểu OpenBot.
- `app/llm/personal.py` chạy `claude -p` hoặc `codex exec` đã đăng nhập trên máy, tắt mọi công cụ, thư mục làm việc trống, bỏ khoá API khỏi môi trường để không tính tiền theo lượng. Không đọc và không lưu mã đăng nhập.
- Giới hạn: chỉ khi `PERSONAL_AI=1` (do `bat-drawing.sh` đặt), từ chối với `ENV=prod`, chỉ tài khoản đã bật dùng được.
- Hết hạn mức hay mất đăng nhập được báo đúng lý do, không còn hiện "không đủ căn cứ". Rà soát hồ sơ báo số câu chưa phán định được khi mô hình lỗi (trước đây bị bỏ qua im lặng).
- Đã thử thật với Claude Code 2.1.356 trên kho pháp lý: 4 câu, 2 câu trong kho trả lời đúng kèm trích nguyên văn, 1 câu kho không tìm ra điều khoản và 1 câu ngoài phạm vi đều trả "không đủ căn cứ".
- Chưa thử thật với ChatGPT: máy kiểm tra không có tài khoản. Chỉ xác nhận Codex 0.180.0 nhận mọi tham số và báo chưa đăng nhập.
- Rủi ro điều khoản của Anthropic ghi trong BAT_DAU.md mục 5 và trên màn hình.
