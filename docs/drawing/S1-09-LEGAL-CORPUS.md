# S1-09: Lô chuẩn bị legal_corpus ngày 17/12/2026

Lô `vanban-20261217T150324444288` chứa đúng sáu tệp trong `official-pdfs.json`.
Mỗi URL PDF được đối chiếu với tệp đính kèm trên trang hồ sơ chính thức tương ứng
của Cổng Thông tin điện tử Chính phủ. Căn cứ phân loại quyền lưu trong từng dòng
manifest: khoản 2 Điều 15 Luật Sở hữu trí tuệ, [văn bản hợp nhất
160/2026/VBHN-LQ-VPQH](https://vanban.chinhphu.vn/?docid=219876&pageid=27160).
Phạm vi chỉ là văn bản nhà nước đã công bố trong lô, không áp dụng cho TCVN hay
tài liệu bên thứ ba được viện dẫn trong đó.

| Văn bản | Số trang PDF | Cờ `needs_ocr` |
|---|---:|---:|
| 146/2026/VBHN-LQ-VPQH (Xây dựng) | 60 | 59 |
| 135/2025/QH15 (Xây dựng) | 68 | 68 |
| 35/2024/QH15 (Đường bộ) | 69 | 0 |
| 49/VBHN-VPQH (Đường bộ) | 66 | 0 |
| 57/2024/TT-BGTVT (gồm QCVN 117:2024/BGTVT) | 11 | 1 |
| 15/2023/TT-BXD (QCVN 07:2023/BXD) | 130 | 130 |
| **Tổng** | **404** | **258** |

Gói ngoài Git: `legal_corpus-s109-20261217.zip` (59.805.751 byte).
SHA-256: `299da6fb6d38620827f68088a648e11bb8c059eac96c26213b244ca9707f3147`.

- `raw/<lô>/<sha256>.pdf`: nguyên byte từ URL đính kèm qua HTTPS.
- `normalized/<lô>/manifest.csv`: đường dẫn, SHA-256, URL, quyền sử dụng,
  mốc xử lý UTC và số trang. `errors.json`: không có lỗi tải/chuẩn hóa.
- `normalized/<lô>/<sha256>.jsonl`: mỗi dòng là một trang PDF (từ 1).
  `needs_ocr` là cảnh báo theo độ dài text trích xuất; có thể là trang trống.
  `needs_review` cũng chưa được người duyệt.
- `handoff.json`: URL hồ sơ chính thức, thời điểm nhận tệp UTC, thời điểm
  chuẩn hóa và danh sách chính xác các trang mang cờ OCR.
- `SHA256SUMS`: kiểm tra từ thư mục giải nén bằng `sha256sum -c SHA256SUMS`.

Tái lập trên máy có mạng: `uv sync --frozen`, rồi chạy
`uv run python docs/drawing/collect_sources.py --root <thư-mục-ngoài-Git>`.
Ở lượt này dùng curl tải PDF do môi trường chạy dùng proxy SOCKS mà httpx không
có gói tùy chọn tương ứng; chuyển đúng byte đã tải vào collector qua transport
nội bộ. Kiểm lại hash nguyên byte và hash JSONL sau khi chuẩn hóa, không ghi đè lô.

Lô này chưa OCR, chưa duyệt hiệu lực, chưa đưa vào chỉ mục và không thay đổi
quy tắc hay ngưỡng. Bàn giao S1-10 để xử lý các bước pháp lý và lập chỉ mục.
