# Nhật ký Duet · 26/12/2026 · Hai luật mới năm 2026 trong Hỏi đáp

- Nạp Luật Đất đai 47/2026/QH16 (112 điều) và Luật Đấu thầu 60/2026/QH16 (59 điều) từ bản quét chính thức. Số điều, số khoản và chữ điểm liền mạch. Các đầu dòng đọc sai đã soi ảnh trang; lỗi dấu hay gặp lập bằng cách so với bản chữ của các luật khác rồi bỏ những cặp dễ nhầm. Duet tự soi, chưa có người thứ hai xem. Nội dung từng khoản chưa so từng chữ.
- Bộ đọc bản quét: tự sửa chữ điểm đọc lẫn (d và đ, c và e) khi điểm trước và sau cho thấy chữ đúng; đọc cả trang như một khối cho trang quét nghiêng (`whole_pages`), vì trước đó dòng bị cắt đôi và xáo thứ tự.
- Luật mới chưa tới ngày áp dụng không chen vào kết quả khi luật cũ còn trong kho; điều khoản luật cũ có lời nhắc ngày bị thay.
- Nạp lại cả 16 văn bản từ đầu: 6.129 đoạn. Bản có chữ sẵn, ba phần QCVN 07 và Luật Đầu tư công không đổi chữ nào; Luật Xây dựng đổi 21 đoạn và Nghị định 207 đổi 19 đoạn, do sửa chữ điểm và bỏ số trang đọc nhầm.
- Đo với e5-small: 163/178 câu đúng trong 5 kết quả đầu, MRR 0,75. 164 câu cũ: 148 lên 150. 14 câu mới: 13. Câu mới do Duet soạn sau khi đọc luật nên dễ hơn câu thật.

Chưa làm được
- Luật 42/2026/QH16 chưa nạp: đây là luật sửa đổi, khoản của luật được sửa nằm trong khoản của luật sửa nên nhãn trích dẫn sẽ sai. Danh mục giấy tờ đã trích phần phòng cháy của luật này.
- Kho đã nạp trước đó cần chạy lại `nap-phap-ly.sh` hoặc tạo máy mới để có hai luật này.
