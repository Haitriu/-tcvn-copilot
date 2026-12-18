# Tiến độ so với kế hoạch tổng thể (cập nhật 17/12/2026)

Đọc cùng `KE_HOACH_TONG_THE.md` và `PHAN_CONG_DOT_DUET.md`. File này chỉ ghi trạng thái, không đổi kế hoạch.

## Mục tiêu của dự án và khoảng cách còn lại

Mục tiêu: kỹ sư tải hồ sơ thiết kế dưới mọi dạng tệp, hệ thống dựng 3D đặt lên bản đồ thật, tự kiểm tra kỹ thuật, kiểm tra pháp lý, rồi đề xuất phương án tối ưu hơn.

| Khả năng | Trạng thái |
|---|---|
| Đọc LandXML, DXF (lớp `TIM_TUYEN`), bản phác | Có, từ trước |
| Đọc PDF, IFC, DWG, ảnh bản vẽ | **Chưa có** (G2) |
| Mô hình nhiều tuyến, cầu, nguồn gốc từng giá trị (`InfraModel` v2) | Có (S1-03), chưa có parser nào điền vào |
| Dựng thân đường 3D (GLB) | Có, từ trước |
| Dựng cầu 3D: bản mặt, trụ, mố, cầu dẫn | Có (S2-01), đo khớp tham số trong 1 cm |
| Đặt công trình lên bản đồ: hai điểm neo, khớp tim đường, xoay, nâng | Có (S2-03), sai dưới 1 cm |
| API theo dự án cho mô hình hạ tầng, phép đặt, GLB cầu | Có (PR #46) |
| Chỉ mục dự án, phiên bản, lần chạy trong DB | Có (S1-01) |
| Gói hiện trạng ngoại tuyến (OSM, DEM) và nối vào pipeline | Có (S1-04, S1-07). Gói `hn01` thật ở ngoài Git, chưa kiểm G-CROSS trên đó |
| Giao diện đặt công trình, hiện cầu trên Cesium | Đang làm (S2-04, PR #50 của Dot): CI E2E đỏ vì lần tải `bridge.glb` từ giao diện bị 401, chờ Dot sửa |
| Kiểm kinh tuyến trục theo tỉnh (G-CRS) | Có (S1-08), **tùy chọn, chưa bật mặc định**: chờ quyết định phạm vi ở #18 và chưa kiểm với GeoJSON HDX thật |
| Kiểm kỹ thuật bằng luật (14 luật đường cao tốc) | Chạy được ở chế độ demo. **Chưa luật nào được chuyên gia duyệt** |
| Chế độ "đã duyệt" và độ phủ năm trạng thái | Có (S0-05) |
| Bộ luật cho đường đô thị, cầu, va chạm, pháp lý | **Chưa có**: cần bản chính thức TCVN 13592:2022, 11823:2017 và quyết định ở CCR-002 |
| Kiểm va chạm 3D với hiện trạng, tĩnh không | **Chưa có** (S2-06) |
| Thanh tra pháp lý: hiệu lực văn bản, thành phần hồ sơ | **Chưa có** (G3). Lô 6 PDF pháp lý đã thu (S1-09, 404 trang, 258 trang cần OCR) nhưng nằm ngoài Git; S1-10 (nạp, golden set, đo `hit@k`/`mrr`) bị chặn vì gói không có trong môi trường của Duet |
| Mô phỏng giao thông trước và sau | **Chưa có** (G4) |
| Tối ưu phương án | **Chưa có** (G5) |
| Xuất IFC 4.3 | **Chưa có** (S2-07) |
| CI: pytest, ruff, build, E2E, Docker Compose khói thử | Có, bắt buộc trên `main` |

## Việc chỉ chủ dự án làm được

1. Trả lời CCR-001 (#9) và CCR-002 (#23). Hai phiếu đã vào `main` dưới dạng đề xuất, chưa phải quyết định.
2. Chuyên gia duyệt luật: ghi tên vào `verified_by`. Cho tới lúc đó không luật nào được dùng để kết luận.
3. Bản chính thức TCVN 13592:2022 và TCVN 11823:2017 (S2-10, S2-09 chờ).
4. Quyết định phạm vi dữ liệu ranh giới tỉnh và bảng kinh tuyến trục VN-2000 (S1-06, #18), để bật kiểm S1-08 mặc định.
4b. Đặt gói `legal_corpus-s109-20261217.zip` ở chỗ Duet đọc được, để làm S1-10 (#22).
5. Hồ sơ thiết kế thật, có đáp án đã biết, để đo độ chính xác bộ đọc (hiện chưa có hồ sơ thật nào).
6. Quyết định giấy phép thư viện: IfcOpenShell (LGPL) cho xuất và kiểm IFC; công cụ sinh kiểu TypeScript.
7. Review thật: hiện Dot và Duet dùng chung một tài khoản, mọi PR vào `main` chỉ có CI kiểm tra.

## Rủi ro đã thấy

- **Chưa thể kết luận pháp lý hay kỹ thuật tin cậy** khi chưa luật nào được duyệt. Mọi kết quả hiện là "cần kiểm tra".
- **DEM Copernicus 30 m là DSM**, không dùng được cho cao độ thiết kế hay khối lượng.
- **OSM không phải dữ liệu khảo sát**: không có tĩnh không, chiều cao ray hay bề rộng đường đáng tin.
- **Google Photorealistic 3D Tiles chưa xác nhận phủ Hà Nội** (báo cáo S0-09).
- **Đọc PDF và ảnh là phần rủi ro nhất**: nghiên cứu cho thấy mô hình thị giác ảo giác nhiều ở khối tiêu đề và số liệu. Thiết kế đã chặn bằng quy tắc "giá trị OCR hoặc thị giác chưa xác nhận thì luật ra `insufficient_data`".
