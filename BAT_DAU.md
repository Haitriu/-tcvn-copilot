# Bắt đầu

> Chưa có máy tính? Làm theo [DIEN_THOAI.md](DIEN_THOAI.md) để chạy hệ thống trên máy của GitHub và mở bằng điện thoại.

Cách mở hệ thống trên máy của bạn và xem thử trong khoảng 10 phút. Bản bàn giao cũ ngày 15/12 nằm ở [docs/drawing/BAN_GIAO_2026-12-15.md](docs/drawing/BAN_GIAO_2026-12-15.md).

## 1. Chuẩn bị (một lần)

Cần khoảng 3 GB đĩa trống và mạng Internet. Chọn đúng máy của bạn:

- **Windows 10 hoặc 11:** làm bước A rồi bước B.
- **Ubuntu hoặc Linux tương tự:** làm bước B.
- **Mac:** cách này chưa chạy được. Dùng [máy của GitHub](DIEN_THOAI.md), mở bằng trình duyệt nào cũng được.

### A. Bật Ubuntu trên Windows

Bấm chuột phải vào nút Start, mở **Terminal (Admin)** hoặc **PowerShell (Admin)**, dán lệnh này rồi khởi động lại máy ([hướng dẫn của Microsoft](https://learn.microsoft.com/en-us/windows/wsl/install)):

```powershell
wsl --install
```

Mở ứng dụng **Ubuntu** trong menu Start, đặt tên và mật khẩu khi được hỏi. Từ đây, mọi lệnh đều gõ trong cửa sổ Ubuntu.

### B. Cài công cụ

Chạy lần lượt từng lệnh. Lệnh đầu cài Git và bộ đọc chữ trên bản quét:

```bash
sudo apt-get update && sudo apt-get install -y git curl tesseract-ocr-vie
```

Cài [uv](https://docs.astral.sh/uv/), công cụ tải Python và thư viện:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Cài Node.js 22 bằng [nvm](https://github.com/nvm-sh/nvm):

```bash
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.42.0/install.sh | bash
```

Đóng cửa sổ Ubuntu, mở lại, rồi chạy:

```bash
nvm install 22
```

Tải mã nguồn:

```bash
git clone https://github.com/Haitriu/-tcvn-copilot.git tcvn-copilot
```

## 2. Mở hệ thống

```bash
cd tcvn-copilot && bash bat-drawing.sh
```

Lần đầu mất vài phút để tải thư viện. Khi xong, cửa sổ lệnh hiện địa chỉ http://127.0.0.1:5173, tài khoản `demo` và mật khẩu. Mở địa chỉ đó bằng Chrome hoặc Edge, trên Windows cũng vậy. Giữ cửa sổ lệnh mở, nhấn Ctrl+C để dừng. Lần sau chỉ cần chạy lại lệnh trên; dự án và mật khẩu vẫn còn.

Lấy bản mới:

```bash
git pull
```

## 3. Xem thử

Đăng nhập, chọn **Duyệt bản vẽ**.

1. **Cầu vượt gần Ngã Tư Sở:** bấm **Mở mẫu**. Bạn thấy cầu 3D trên bản đồ. Bấm **Mở Xưởng 3D** để sửa trực tiếp trên hình ([hướng dẫn](XUONG_3D.md)), hoặc sang thẻ **Đặt cầu** để nhập số rồi dựng lại.
2. **Kiểm va chạm:** thẻ **Giao cắt**, khai báo vật cản, lấy tĩnh không theo quy chuẩn hoặc tự nhập kèm nguồn, rồi bấm kiểm.
3. **Tuyến cao tốc có 8 lỗi gài sẵn:** bấm **Dự án mới**, rồi **Mở mẫu** ở mẫu thứ hai. Bấm từng lỗi để xem vị trí, số đo được và điều khoản.
4. **Phương án:** thẻ **Phương án**, bấm **Tìm phương án**. Hệ thống đổi bán kính và trắc dọc rồi chạy lại kiểm tra.
5. **Báo cáo:** bấm **Xem báo cáo**, in ra giấy A4 hoặc lưu PDF.
6. **Giao thông:** mở mục **Giao thông**, bấm **Nạp ví dụ giả**, rồi **Chạy ước tính** để so trước và sau khi có cầu.

Với bản vẽ của bạn: đặt tên dự án, chọn hệ tọa độ, bấm **Tạo dự án** rồi tải tệp LandXML, DXF, IFC 4.3, bình đồ PDF, bản quét hoặc ảnh chụp thẳng. Bạn cũng có thể vẽ tuyến ngay trên bản đồ (nhập bán kính tại từng đỉnh nếu có). Với bản quét và ảnh, bạn chạm vào hai đầu nét tim tuyến để hệ thống dò phần giữa. Tệp DWG cần lưu thành DXF trước.

## 4. Nạp văn bản pháp luật (một lần, cần mạng)

Sau khi đã mở hệ thống ít nhất một lần, mở thêm một cửa sổ lệnh trong thư mục dự án:

```bash
bash nap-phap-ly.sh
```

Lệnh tải Luật Đường bộ (bản gốc và bản hợp nhất), Luật Xây dựng 135/2025/QH15, Nghị định 217/2026/NĐ-CP và 207/2026/NĐ-CP, Thông tư 34/2026/TT-BXD, ba phần của QCVN 07:2023/BXD (07-2 thoát nước, 07-4 giao thông đô thị, 07-7 chiếu sáng) Thông tư 57/2024/TT-BGTVT kèm QCVN 117:2024/BGTVT, và bản hợp nhất của Luật Đất đai, Luật Đấu thầu, Luật PPP, Luật Đầu tư công, cùng Luật Đất đai và Luật Đấu thầu mới năm 2026 từ kho văn bản Chính phủ, mất khoảng 15 đến 30 phút tùy máy, phần lớn là đọc chữ trên bản quét và lập chỉ mục. Khi được hỏi, gõ `c` để dùng. Nếu lệnh bị ngắt giữa chừng, chạy lại là làm tiếp, văn bản đã nạp không phải tải lại. Sau đó thử mục **Hỏi đáp** và **Hiệu lực**.

Luật Xây dựng, Luật Đầu tư công, hai luật mới năm 2026, Nghị định 207 và QCVN 07 là bản quét nên cần Tesseract để đọc chữ. Bước B ở mục 1 đã cài sẵn. Thiếu Tesseract thì lệnh bỏ qua các văn bản này.

Lỡ bỏ qua câu hỏi đó thì vào mục **Chỉ mục & Eval**, bấm **Dùng kho văn bản này**. Trên 178 câu hỏi mẫu, khoảng 90% có điều khoản đúng trong 5 kết quả đầu. Hãy luôn đọc điều khoản gốc. Chữ đọc từ bản quét có thể sai dấu, sai số nên kết quả luôn kèm lời nhắc và số trang. QCVN 07:2023/BXD mới tra được ba phần 07-2, 07-4 và 07-7; bảy phần còn lại chỉ tra được hiệu lực. Luật Đất đai 2026 áp dụng từ 01/07/2027 và Luật Đấu thầu 2026 từ 01/03/2027; muốn tra trước thì chọn **Áp dụng tại ngày** từ các ngày đó.

## 5. Dùng gói Claude hoặc ChatGPT của bạn (tùy chọn)

Hệ thống gọi phần mềm gốc của hãng đã đăng nhập trên máy này, nên dùng đúng model và hạn mức gói tháng của bạn. Không cần API key.

1. Cài [Claude Code](https://code.claude.com/docs/en/setup) hoặc [Codex](https://github.com/openai/codex). Nếu dùng WSL2 thì cài bên trong WSL2.
2. Đăng nhập, với Claude:

```bash
claude auth login
```

   hoặc với ChatGPT:

```bash
codex login
```

3. Chạy lại `bash bat-drawing.sh`, mở mục **Kết nối AI**, chọn model, bấm **Dùng gói này** rồi **Gọi thử**.

Sau đó mục **Hỏi đáp** tự viết câu trả lời kèm trích dẫn nguyên văn, và **Rà soát hồ sơ** đọc được thông số trong thuyết minh. Một lần rà soát gọi AI nhiều lượt, hồ sơ càng dài càng tốn hạn mức.

- Câu hỏi, điều khoản liên quan và nội dung hồ sơ được gửi tới Anthropic hoặc OpenAI. Đánh dấu **Hồ sơ mật** để không gửi.
- Hệ thống không giữ mật khẩu hay mã đăng nhập. Chỉ tài khoản đã bật mới dùng được gói, và tính năng tự khóa khi chạy ở chế độ máy chủ.
- Anthropic [không cho ứng dụng bên thứ ba dùng gói cá nhân thay cho người dùng của họ](https://code.claude.com/docs/en/legal-and-compliance), và chưa xác nhận kiểu nối này. Chỉ dùng cho chính bạn, trên máy của bạn. Muốn chắc chắn thì dùng API key.

## 6. Đọc kết quả thế nào

- Số liệu trong hai mẫu và ví dụ giao thông là **số giả định**.
- **Chưa ngưỡng nào được chuyên gia xác minh.** Kết quả chỉ để tham khảo, không dùng để kết luận thiết kế đạt hay vi phạm.
- **Đường đô thị** được kiểm theo QCVN 07-4:2023/BXD, gồm cả số làn và dải phân cách khi đã chọn cấp đường, chưa gồm nút giao và hè phố. **Kết cấu cầu chưa có bộ luật.**
- **Tầm nhìn dừng xe** đo riêng ở cuối thẻ **Kiểm tiêu chuẩn**. Bạn tự nhập cao độ mắt và cao độ vật vì quy chuẩn không ghi. Muốn xét nhà, tường hoặc hàng cây thì vẽ chúng ở thẻ **Giao cắt** trước khi đo; không biết cao độ thì kết quả chỉ là "có thể bị che".
- Mục **Hỏi đáp** chỉ tìm điều khoản gần nhất với câu hỏi, trừ khi bạn nối gói AI ở mục 5. Cần nạp văn bản trước, xem mục 4.

Báo cáo tính năng và dữ liệu, dễ đọc: [BAO_CAO_HE_THONG.md](BAO_CAO_HE_THONG.md). Chi tiết kỹ thuật: [docs/ke-hoach/TIEN_DO.md](docs/ke-hoach/TIEN_DO.md).

## 7. Khi gặp lỗi

| Thấy gì | Làm gì |
|---|---|
| "Cần cài uv trước" | Cài uv theo liên kết ở mục 1, mở lại cửa sổ lệnh |
| "Không thể mở cổng 8000" hoặc "5173" | Đóng chương trình đang dùng cổng đó, chạy lại |
| "Demo đang chạy" | Dùng cửa sổ đã mở trước đó |
| Bản đồ nền trống | Kiểm tra mạng. Tuyến, cầu và kết quả kiểm vẫn dùng được |
| "chưa đăng nhập" hoặc "hết hạn mức" ở Hỏi đáp | Vào **Kết nối AI**, bấm **Kiểm tra lại**, hoặc chờ hạn mức mở lại |
| "nvm: command not found" | Đóng cửa sổ lệnh rồi mở lại |
| Lỗi khác | Xem nhật ký trong `data/drawing-demo/` |

Đưa lên máy chủ cho nhiều người dùng: xem dòng đầu của `docker-compose.yml` và `deploy/.env.example`. Bước này chưa được thử trên máy chủ thật.
