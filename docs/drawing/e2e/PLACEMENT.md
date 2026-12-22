# S2-04: thử đặt cầu mẫu

1. Trong **Duyệt bản vẽ**, tạo dự án mẫu, tải `samples/drawing/tuyen_mau.xml` và xử lý.
2. Mở thẻ **Đặt cầu**, bấm mở **Đã có tệp mô hình hạ tầng (JSON)**, tải `samples/drawing/cau_mau_s204.json`, rồi chọn cầu `C1`.
   Đây là hồ sơ tổng hợp để thử giao diện, không phải thiết kế thật. Tải JSON thay mô hình hạ tầng của dự án.
3. Chọn **Hai điểm neo**. Dùng cặp tọa độ dưới đây để thử bàn phím; hoặc bấm nút chọn điểm rồi bấm trên bản đồ. Hệ tọa độ thiết kế lấy từ JSON.

| Điểm | Đông, Bắc (m) | Kinh, vĩ độ WGS84 |
|---|---|---|
| 1 | `500000,2300000` | `105.0018815717,20.7926664283` |
| 2 | `500060,2300000` | `105.0024579272,20.7926664210` |

Để thử **Khớp tim đường**, chọn điểm thiết kế 1 như trên và dùng tim minh họa gồm hai dòng `105.82,21.0` và `105.83,21.0`. Điểm chọn mẫu: `105.825,21.0001`. Tim nhập tay phải là tim đường tham chiếu, không tự lấy tim tuyến đề xuất làm hiện trạng.

**Xem trước phép đặt** hiển thị điểm neo và sai số. Đổi góc hoặc độ nâng sẽ tính lại mà không lưu. Nếu hai cặp neo khác chiều dài quá dung sai API, giao diện hiện lỗi và không cho lưu. **Lưu vị trí và xem cầu** lưu phép đặt và tải GLB thật. Không điền cao độ nền thì dùng chế độ chỉ bản mặt do API hỗ trợ; cao độ gõ tay chỉ là giả định, không dùng để kết luận tĩnh không.

`bash e2e/run.sh` kiểm các luồng với SQLite cục bộ, LLM Fake và ô bản đồ giả, không gọi dịch vụ mạng ngoài. Thời gian kiểm thử đặt cầu tính từ mở công cụ sau khi có kết quả dự án mẫu.

# Khai báo cầu bằng biểu mẫu

Không cần tệp JSON khi tuyến đã có trong dự án và có đủ trắc dọc, mặt cắt ngang. Với tuyến tự vẽ, thêm **Đỉnh trắc dọc** để làm dốc lên, xuống. Sau khi chạy, mở thẻ **Đặt cầu**, nhập lý trình đầu cầu, nhịp, trụ, mố, cầu dẫn và cao độ nền rồi bấm **Dựng cầu**. Cầu nằm đúng tọa độ của tuyến nên không phải neo. Hệ thống không tự điền kích thước nào, chưa tính kết cấu và chưa kiểm khả năng chịu lực. Khi tuyến đổi, cầu cũ vẫn thuộc phiên bản tuyến cũ và giao diện nhắc dựng lại.

`flyover.cjs` chạy cả luồng này gần Ngã Tư Sở, Hà Nội. Vị trí, cao độ và kích thước trong bài là giả định minh họa.
