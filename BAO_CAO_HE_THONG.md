# Báo cáo hệ thống · 27/12/2026

Trạng thái tại thời điểm tạm dừng để chủ dự án tự thử. Cách mở hệ thống: [BAT_DAU.md](BAT_DAU.md) (máy tính), [DIEN_THOAI.md](DIEN_THOAI.md) (điện thoại).

## 1. Tóm tắt

Hệ thống đi được trọn đường: từ bản vẽ hoặc một câu mô tả, dựng 3D trên bản đồ thật, kiểm theo quy chuẩn, tìm phương án tốt hơn, so giao thông, rồi in báo cáo.

**Chưa được dùng để kết luận một thiết kế đạt hay vi phạm**, vì ba lý do:

1. Chưa trị số nào được kỹ sư có chứng chỉ hành nghề ký duyệt (0 trên 39).
2. Chưa thử với hồ sơ thiết kế thật nào. Mới thử bằng mẫu tự tạo và vài tệp mẫu công khai.
3. Chưa có luật kiểm kết cấu cầu.

| Mục tiêu ban đầu | Mức hiện tại |
|---|---|
| Nhận bản vẽ mọi dạng | Phần lớn. Thiếu DWG |
| Dựng 3D trên bản đồ thật | Dùng được, là mô hình khối, chưa có cốt thép |
| Kiểm đạt chuẩn kỹ thuật | Đường cao tốc và đường đô thị. Chưa có cầu, nút giao |
| Kiểm vi phạm pháp luật | Tra luật và nhắc giấy tờ cần có. Chưa kiểm hồ sơ có đúng luật |
| Đưa bản vẽ tối ưu hơn | Có, theo số vi phạm, chi phí và nhà bị chạm |
| Tối ưu luồng giao thông | Một nút có đèn, chưa hiệu chỉnh bằng số xe thật |

## 2. Tính năng theo từng mục trên màn hình

### Duyệt bản vẽ (phần chính)

**Đưa thiết kế vào**

| Nguồn | Đọc được gì | Bạn phải làm thêm |
|---|---|---|
| LandXML 1.1, 1.2 | Bình đồ, trắc dọc, siêu cao, mặt cắt | Chọn tuyến nếu tệp có nhiều tuyến |
| DXF | Tim tuyến | Chọn nét tim; khai mặt cắt và trắc dọc |
| IFC 4.3 | Bình đồ, trắc dọc, siêu cao | Khai mặt cắt nếu tệp từ phần mềm khác |
| PDF vẽ bằng phần mềm | Bình đồ, bảng trắc dọc, mặt cắt ngang | Xác nhận tim, tỉ lệ, vị trí trên bản đồ |
| PDF quét, ảnh chụp | Như trên, kém chắc chắn hơn | Chạm hai đầu tim tuyến; chạm bốn góc giấy nếu ảnh nghiêng |
| Một câu tiếng Việt | Cầu vượt: số nhịp, số làn, tĩnh không | Chạm tuyến trên bản đồ, xem lại các số giả định |
| Vẽ tay trên bản đồ | Tuyến, bán kính, siêu cao, mặt cắt | |

**Xem và sửa**
- Đường và cầu 3D trên bản đồ; bản vẽ 2D gồm bình đồ, trắc dọc, mặt cắt ngang và dọc cầu.
- **Đặt cầu:** nhập nhịp, trụ, mố, móng, lan can, cầu dẫn bằng biểu mẫu.
- **Xưởng 3D:** kéo hoặc gõ lệnh để sửa, hoàn tác, đo, cắt, tách rời, ước tính uốn, trình tự dựng, lái thử, khối lượng, chi phí theo đơn giá bạn nhập. Mở được tệp STEP để so.

**Kiểm tra và cải thiện**
- **Kiểm tiêu chuẩn:** bấm từng lỗi để xem vị trí, số đo, trị số yêu cầu và điều khoản. Thiếu số liệu thì báo "thiếu dữ liệu", không báo đạt.
- **Tầm nhìn dừng xe**, có xét lan can, nhà và vật cản bạn vẽ.
- **Giao cắt:** đo khoảng hở giữa cầu và vật cản, so tĩnh không theo quy chuẩn.
- **Phương án:** tự đổi bán kính, trắc dọc, vị trí đỉnh tuyến; so vi phạm, đào đắp, chi phí; áp dụng thành phiên bản mới và quay lại được.
- **Pháp lý:** trả lời vài câu, nhận danh mục giấy tờ và bước cần có, kèm trích luật; tính cấp công trình.
- **AI giải thích lỗi**, chỉ khi đã nối AI.

**Xuất ra:** DXF, IFC 4.3, GLB, STL, 3MF, STEP, phiếu Excel, báo cáo in A4 hoặc PDF.

### Các mục khác

| Mục | Làm được | Lưu ý |
|---|---|---|
| Hỏi đáp | Tìm điều khoản luật theo từ và theo nghĩa; có AI thì viết câu trả lời kèm trích nguyên văn | Phải nạp luật trước, BAT_DAU mục 4 |
| Rà soát hồ sơ | Đọc thuyết minh Word, PDF; kiểm văn bản viện dẫn còn hiệu lực không; xuất Word, Excel | So thông số cần AI |
| Giao thông | So trước và sau khi có cầu cho một nút có đèn; tự thử cầu ở mọi hướng; chuyển hướng tốt nhất sang dựng cầu | Ví dụ sẵn là số giả |
| Hiệu lực | Tra văn bản còn hiệu lực, bị sửa hay thay thế theo ngày | |
| Kho văn bản | Nạp thêm luật hoặc tài liệu kỹ thuật | Kho kỹ thuật đang trống |
| Kết nối AI | Dùng gói Claude hoặc ChatGPT đã đăng nhập trên máy | Đã thử Claude, chưa thử ChatGPT |
| Tài khoản, quản trị | Đăng ký, phân quyền, đổi mật khẩu, giới hạn dung lượng, sao lưu | Chưa chạy trên máy chủ thật |

## 3. Dữ liệu đang có

### Luật kiểm kỹ thuật (39 mục, chưa mục nào được ký)

| Bộ | Số mục | Nguồn | Nội dung |
|---|---|---|---|
| Đường cao tốc | 16 | QCVN 117:2024/BGTVT, TCVN 5729:2012 | Bán kính, chuyển tiếp, siêu cao, dốc dọc, cong đứng, làn, lề, dải phân cách, đào đắp, ranh giới, giao cắt |
| Đường đô thị | 17 | QCVN 07-4:2023/BXD | Như trên, thêm số làn theo cấp đường, dốc ngang theo loại mặt đường |
| Tĩnh không | 4 | QCVN 07-4:2023/BXD | 5 m; 4,75 m; 4,5 m; 2,5 m |
| Tầm nhìn dừng xe | 2 | QCVN 117, QCVN 07-4 | Cao tốc và đô thị |

Bốn luật cao tốc dẫn TCVN 5729:2012 chưa đối chiếu được vì chưa có bản chính thức.

### Văn bản pháp luật (16 văn bản, tải từ kho của Chính phủ khi bạn chạy lệnh nạp)

- **Xây dựng, đường bộ:** Luật Đường bộ (bản gốc và hợp nhất), Luật Xây dựng 135/2025/QH15, Nghị định 217/2026 và 207/2026, Thông tư 34/2026/TT-BXD.
- **Quy chuẩn:** QCVN 117:2024/BGTVT; QCVN 07:2023/BXD phần thoát nước (07-2), giao thông đô thị (07-4), chiếu sáng (07-7).
- **Đất đai, đấu thầu, đầu tư:** Luật Đất đai và Luật Đấu thầu hiện hành, hai luật mới năm 2026 (áp dụng năm 2027), Luật PPP, Luật Đầu tư công.

Ngoài ra có sẵn trong mã:
- 58 dòng hiệu lực và 42 quan hệ sửa đổi, thay thế giữa các văn bản.
- 46 giấy tờ và bước thủ tục, dẫn 21 nguồn. Chưa có luật sư duyệt.
- 24 bảng số chép tay từ ba phần QCVN 07. Chưa có người thứ hai xem.
- 178 câu hỏi mẫu để đo tìm kiếm: khoảng 90% ra đúng điều khoản trong 5 kết quả đầu, đo lại trên bản cài mới ngày 27/12. Câu hỏi do AI tự soạn.

### Bản đồ và địa hình

| Dữ liệu | Phạm vi | Dùng để |
|---|---|---|
| Nền OpenStreetMap | Toàn quốc, cần mạng | Xem vị trí |
| Cao độ Copernicus 30 m | **Chỉ vùng thử ở Hà Nam** | Đào đắp sơ bộ. Có lẫn nhà và cây, không dùng cho thiết kế |
| Sông, đường, khu dân cư OSM | **Chỉ vùng thử ở Hà Nam** | Tìm giao cắt |
| Nhà quanh Ngã Tư Sở | Lớp minh họa | Phần lớn không có chiều cao thật |

Ngoài vùng thử, hệ thống báo thiếu dữ liệu cho đào đắp và giao cắt. Đó là đúng, không phải lỗi.

### Mẫu có sẵn

- Cầu vượt gần Ngã Tư Sở: số liệu giả định.
- Tuyến cao tốc có 8 lỗi gài sẵn.
- Trong `samples/drawing/`: tệp LandXML, DXF, IFC, PDF, bản quét và ảnh chụp nghiêng để thử tải lên. Tất cả là **mẫu giả**, không phải hồ sơ thật.

### Chưa có dữ liệu

Hồ sơ thiết kế thật, số xe đếm thật, đơn giá xây dựng, TCVN 11823:2017 (cầu), TCVN 13592:2022, bảy phần còn lại của QCVN 07, Nghị quyết 254/2025/QH15, cao độ khảo sát.

## 4. Chưa làm được

- Mở DWG trực tiếp (phải lưu thành DXF), IFC chỉ có hình khối, giấy nhàu hoặc cong.
- Kiểm độ bền cầu, cốt thép, móng, nút giao, hè phố.
- Kết luận hồ sơ hợp pháp, xét quy hoạch và chỉ giới.
- Mô phỏng nhiều nút giao thông.
- Chạy trên máy chủ lâu dài cho nhiều người. Kịch bản cài có sẵn, chưa thử thật.

## 5. Đã kiểm tra đến đâu

- 2.106 kiểm thử tự động phần máy chủ và các bài chạy trên trình duyệt đều đạt.
- Đã cài lại từ đầu trên một thư mục trống (Linux) và mở được. **Chưa thử trên Windows thật và điện thoại thật.**
- Mã chỉ do AI viết và rà. Chưa có người thứ hai xem.

## 6. Gợi ý thử trong 30 phút

1. Mở mẫu cầu vượt Ngã Tư Sở, xoay thử, vào **Xưởng 3D** gõ `nhịp 3 dài 55 m`.
2. Mở mẫu cao tốc có lỗi, bấm từng lỗi, rồi sang **Phương án**, bấm **Tìm phương án**.
3. Gõ vào ô **Dựng cầu vượt từ một câu**: "Cầu vượt 5 nhịp 30 m, 4 làn xe, tĩnh không 4,75 m", chạm tuyến ở Láng – Nguyễn Trãi.
4. Tải một tệp của chính bạn. Đây là phần cần thử nhất.
5. Sang **Giao thông**, nạp ví dụ, chạy ước tính.
6. Nạp luật rồi hỏi: "Làn dừng khẩn cấp đường cao tốc rộng bao nhiêu?"

Khi gặp lỗi, ghi lại: đang ở mục nào, vừa bấm gì, ảnh màn hình (che mật khẩu), và tệp đã tải nếu được phép chia sẻ.
