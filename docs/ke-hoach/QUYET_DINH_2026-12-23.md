# Quyết định ngày 23/12/2026

Chủ dự án giao Duet rà soát và quyết năm mục trong báo cáo sáng 23/12. File này ghi kết quả, căn cứ, và phần Duet không quyết thay được. Chủ dự án có thể đổi bất kỳ quyết định nào.

## 1. Người duyệt luật

**Quyết định:** Duet không duyệt thay. Mọi luật giữ `verified_by: null`. Duet chuẩn bị phiếu để kỹ sư chỉ còn việc đối chiếu và ký.

- Tạo phiếu: `cd backend && uv run python -m app.drawing.review_sheet ../phieu.html`, mở bằng trình duyệt rồi in A4.
- Phiếu có trị số, điều khoản, trang, liên kết tới bản chính thức và kết quả Duet đã dò (`rules/doi-chieu.yaml`). Mỗi dòng có dấu nội dung: sửa trị số thì dấu đổi, chữ ký cũ không dùng được cho luật mới.
- Người duyệt nên là kỹ sư cầu đường có chứng chỉ hành nghề thiết kế công trình giao thông còn hiệu lực. Chủ dự án chọn người.

**Vì sao không tự duyệt:** Duet dò được con số có khớp văn bản không. Việc luật có áp dụng đúng trường hợp hay không cần người chịu trách nhiệm nghề nghiệp.

## 2. TCVN 13592:2022 và TCVN 11823:2017 (#58)

**Quyết định:** không chờ và không dùng bản không rõ nguồn. Bộ luật đường đô thị lấy từ **QCVN 07-4:2023/BXD**, là quy chuẩn bắt buộc, công bố miễn phí tại [kho văn bản Chính phủ](https://datafiles.chinhphu.vn/cpp/files/vbpq/2024/01/15-bxd.pdf).

- `rules/do_thi_v1.yaml`: 10 luật có trị số cho 20 đến 100 km/h, đọc trên ảnh trang quét 48 đến 52.
- `rules/tinh_khong_v1.yaml`: tĩnh không 5,0 / 4,75 / 4,5 / 2,5 m (mục 2.9.6, trang 65). Người dùng chọn loại đường bên dưới, hệ thống không tự chọn.
- Quy chuẩn còn hiệu lực: Sửa đổi 1:2025 (Thông tư 42/2025/TT-BXD) chỉ sửa QCVN 07-1 và 07-9. Thông tư 74/2026/TT-BXD chỉ thêm QCVN 07-11 về bãi đỗ xe, từ 30/03/2027. Duet không tìm thấy văn bản nào khác sửa 07-4, nhưng không khẳng định được là không có.

**Chưa đưa vào luật**, vì mô hình chưa có dữ liệu cần thiết: nút giao, số làn và bề rộng đường theo cấp đường, dải phân cách, dốc ngang, tầm nhìn, giảm dốc ở cong nhỏ (Bảng 2), dốc tối đa 4 % ở đường lên cầu vượt có xe thô sơ (mục 2.2.2.3, trang 50).

**Bổ sung 26/12/2026 (CCR-025, CCR-026):** đã đưa vào luật dốc ngang (Bảng 5), giảm dốc ở cong nhỏ (Bảng 2), số làn (Bảng 3) và dải phân cách (mục 2.2.3.2.2). Các mục còn lại ở trên vẫn chưa có.

**Vẫn cần TCVN 11823:2017** cho kết cấu cầu. TCVN 13592:2022 chỉ còn cần cho phần chi tiết hơn quy chuẩn.

## 3. Tệp DWG (#62)

**Quyết định:** nhận DXF do chính người vẽ xuất ra, giữ DWG gốc để đối chiếu. Không kèm bộ chuyển đổi: bên thứ ba có thể làm mất đối tượng mà không báo, và giấy phép cần xét riêng. Chọn tệp `.dwg` thì hệ thống chỉ cách lưu thành DXF.

## 4. Phiếu thiết kế và dữ liệu của Dot

| Việc | Quyết định |
|---|---|
| CCR-001 (#9) | Duyệt như đã làm. `vertical_datum` để trống được, nhưng khi trống thì không so với DEM. Loại kết cấu là chuỗi tự do tới khi có chuyên gia. Chưa dùng bộ sinh kiểu TypeScript |
| CCR-002 (#23) | Duyệt hướng: giữ v1, `RuleV2` chạy song song. Chỉ làm khi có luật cần công thức hoặc nội suy, vì bộ luật đô thị vẫn vừa với v1. Người duyệt ghi ở tệp riêng agent không sửa. Trích nguyên văn chỉ với văn bản pháp luật công khai; tiêu chuẩn mua về thì ghi mã băm và số trang |
| CCR-003 (#85) | Duyệt. Làm A và B (kho và tra cứu) trước, C (dùng trong hỏi đáp) sau. Mọi người xem được, luôn kèm nhãn |
| Nơi lưu dữ liệu (#7) | Thư mục riêng trên máy, ngoài Git, dùng công cụ Dot đã làm. Chưa mở dịch vụ trả tiền. Xét lại khi có hồ sơ thật lớn |
| Nhà 3D (#10) | Dùng khối nhà OSM để minh họa. Không dùng Google 3D Tiles. Không kết luận va chạm từ chiều cao ước lượng: chỉ 28 trong 1.105 nhà có chiều cao hoặc số tầng |
| Ranh giới tỉnh (#18) | Chỉ dùng làm lớp cảnh báo sơ bộ, có ghi nguồn. Không phải căn cứ pháp lý |

## 5. Bảng hiệu lực và 20 câu hỏi mẫu (#22)

**Đã rà:** cả 16 dòng và 20 câu khớp bản gốc. Bảng còn thiếu văn bản sửa đổi, đã thêm 6 dòng và 3 quan hệ:

- Luật Quy hoạch 112/2025/QH15 có sửa Luật Đường bộ. Bản hợp nhất 49/VBHN-VPQH **chưa gồm** phần này, nên hỏi đáp từ 01/03/2026 có cảnh báo.
- 42/2025/TT-BXD, 81/2026/VBHN-TT-BXD, 74/2026/TT-BXD, QCVN 07-11:2026/BXD, và QCVN 07-4:2023/BXD tách riêng.

**Sửa thêm:** câu hỏi ngoài phạm vi kho nay được báo là các đoạn có thể không liên quan. Trên 30 câu thử, báo đúng 8 trong 10 câu ngoài phạm vi và không báo nhầm câu nào trong phạm vi. Ngưỡng chọn trên chính 30 câu đó, nên con số thực tế có thể thấp hơn.

Đây là Duet tự rà việc của mình, **không phải** rà soát độc lập.

## Việc vẫn cần con người

1. Kỹ sư ký phiếu duyệt trị số.
2. Vài hồ sơ thiết kế thật đã biết đáp án.
3. Bản TCVN 11823:2017 hợp pháp, khi muốn kiểm kết cấu cầu.
4. Số đếm xe thật, khi muốn dùng kết quả giao thông.
