# Hướng dẫn cho thành viên nạp dữ liệu (TCVN-Copilot)

Bạn không cần code. Bạn dùng web để: nạp văn bản, khai báo hiệu lực, viết câu hỏi kiểm thử, đánh giá câu trả lời, bấm re-index.

## 1. Văn bản cần tìm
- TCVN/QCVN ngành cầu đường (vd. TCVN 4054, TCVN 5729, TCVN 11823, QCVN 41), Luật Xây dựng, Nghị định & Thông tư quản lý chi phí, định mức.
- **Chỉ nạp bản có nguồn hợp pháp.** Ghi rõ nguồn (URL / nơi mua) khi upload.
- Ưu tiên file PDF có chữ (chọn được text) hoặc DOCX. Bản scan vẫn nạp được nhưng sẽ bị đánh dấu "cần OCR".

## 2. Khai báo hiệu lực
Với mỗi văn bản: số hiệu, ngày ban hành, ngày hiệu lực, trạng thái; và quan hệ: thay thế / sửa đổi / bãi bỏ / hướng dẫn văn bản nào. Có thể nạp hàng loạt bằng CSV:
`from_doc,relation,to_doc,effective_date` (vd. `TCVN 4054:2005,thay_the,TCVN 4054:1998,2005-xx-xx`).

## 3. Ca kiểm thử (golden set)
Mỗi dòng: câu hỏi, văn bản + điều khoản đúng, các ý bắt buộc trong câu trả lời. Càng nhiều ca, đánh giá càng tin cậy.

## 4. Hồ sơ mẫu
Thuyết minh/dự toán đã ẩn danh, kèm danh sách lỗi đã biết (để đo hệ thống bắt được bao nhiêu).

## 5. Vòng lặp
Nạp → bấm **Re-index** → xem trang **Eval** (metric so với bản đang dùng) → admin duyệt **Promote**.
Khi dùng hỏi đáp/rà soát, bấm 👍/👎 và sửa — phản hồi này dùng để train lại bộ xếp hạng.
