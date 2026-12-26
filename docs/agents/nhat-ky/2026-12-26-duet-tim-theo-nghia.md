# Nhật ký Duet · 26/12/2026 · Tìm điều luật theo nghĩa

- Thử multilingual-e5-small (giấy phép MIT, bản ONNX uint8, 118 MB) trên 164 câu mẫu. Chỉ theo từ: 137 câu có đúng điều khoản trong 5 kết quả đầu. Thêm thứ hạng theo nghĩa: 148 câu, MRR 0,65 lên 0,72. Trọng số 1 đến 3 đều được 145 đến 150 câu, chọn 2.
- Chọn bản uint8 thay cho bản int8 AVX-512 vì chưa thử được bản sau trên CPU không có lệnh VNNI, nơi nó có thể tràn số.
- `EMBEDDER=auto`: có tệp mô hình thì dùng, không thì tra theo từ. `nap-phap-ly.sh` và `trien-khai.sh` tự tải, kiểm mã SHA-256. Kho đã nạp từ trước được lập lại chỉ mục khi chạy lại lệnh nạp.
- Lập chỉ mục 5.312 đoạn mất khoảng 200 giây với 4 lõi, khoảng 6 phút với 2 lõi, đỉnh 0,7 GB bộ nhớ.
- Sao lưu không chép tệp mô hình. Sau khi khôi phục, chạy lại lệnh nạp để tải lại; trong lúc đó vẫn tra được theo từ.

Chưa làm
- Kho tài liệu kỹ thuật vẫn tra theo từ vì chưa có câu hỏi mẫu để đo.
- Chưa thử mô hình lớn hơn (bge-m3, 2,3 GB). Câu hỏi do Duet soạn, chưa có người duyệt.
- Chưa chạy trên Codespaces thật.
