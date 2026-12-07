# Đánh giá ý tưởng TCVN-Copilot

Nguồn: "2. Ý tưởng 4.0 (Triều).docx", mục IV.

## Kết luận
- Khả thi kỹ thuật **8/10**; khả thi dữ liệu/pháp lý **5/10**.
- Nên làm **trước** SmartPave: ít phụ thuộc dữ liệu hiếm, demo nhanh, thành viên dễ đóng góp (nạp văn bản, viết ca test).

## Điểm mạnh
- Nhu cầu thật: kỹ sư/thẩm tra phải đối chiếu hàng trăm TCVN, QCVN, Luật, Nghị định, Thông tư; văn bản sửa đổi liên tục.
- RAG là công nghệ chín; giá trị khác biệt nằm ở **quản lý hiệu lực văn bản** và **rule kiểm tra thông số** — hai thứ LLM phổ thông làm kém.

## Rủi ro & cách xử lý
| Rủi ro | Mức | Xử lý |
|---|---|---|
| Bản quyền TCVN (nhiều tiêu chuẩn là bản có phí) | Cao | Chốt nguồn hợp pháp trước khi nạp; trường `source`/`license` bắt buộc khi upload; văn bản luật (vbpl.vn) công khai hơn |
| Hồ sơ dự án nhạy cảm, gửi lên API LLM | Cao | Cờ `confidential` (không gửi ngoài), ẩn danh hoá tuỳ chọn, `LLMProvider` thay được bằng model local |
| PDF scan, bảng biểu, công thức | Trung bình | Parser bố cục + đánh dấu `needs_ocr`; LLM vision chỉ cho bảng khó (giai đoạn sau) |
| Ảo giác trích dẫn | Cao | Verifier bằng code: trích dẫn phải có nguyên văn trong chunk; hiệu lực tra DB, không hỏi LLM |
| Tuyên bố "loại bỏ triệt để lỗi" | — | Định vị "hỗ trợ rà soát, người quyết định"; đo bằng recall lỗi + citation precision trên bộ test có đáp án |
| "Giảm 60–70% thời gian" chưa có căn cứ | — | Đo thực nghiệm khi thử với hồ sơ thật (bấm giờ có/không công cụ) |

## Chỗ nào dùng gì
| Việc | Công cụ | Lý do |
|---|---|---|
| Chia chunk Điều/Khoản/Bảng | Regex/luật | Cấu trúc VN đều, xác định, miễn phí |
| Trích số hiệu văn bản trong hồ sơ | Regex (LLM dự phòng) | Rẻ, chính xác |
| Kiểm hiệu lực/thay thế | DB đồ thị quan hệ | 0 ảo giác |
| Truy xuất | bge-m3 hybrid + BM25 + reranker; **fine-tune bằng phản hồi** | Đây là phần "train lại" thật |
| Trích thông số từ thuyết minh/dự toán | LLM structured output (Haiku, Sonnet cho ca khó) | Văn bản tự do |
| So ngưỡng số | Rule DSL YAML (người duyệt) | Chính xác, kiểm toán được |
| Phán định định tính | LLM judge bắt buộc trích dẫn + verifier | Cần hiểu ngữ cảnh |
| Giảm chi phí dài hạn | Chưng cất phán định đã duyệt → classifier nhỏ | API chỉ còn ca khó |

## Vòng "train lại" cho thành viên
Nạp văn bản → re-index (job) → eval tự động trên golden set → so với champion → admin promote.
Phản hồi chấp nhận/bác trên kết quả → cặp (câu hỏi, đoạn đúng/sai) → fine-tune reranker → eval → promote.
