# Nhật ký Duet · đọc IFC (22/12/2026)

- Đọc tim tuyến IFC 4.3 bằng mã tự viết: `parsers/step.py` (STEP, quét tuyến tính, có giới hạn) và `parsers/ifc.py` (IfcAlignment sang `RoadModel`). Tải lên, xử lý, phiên bản, kiểm văn bản viện dẫn và chọn tuyến khi tệp có nhiều tuyến (`POST /drawing/projects/{id}/ifc-plan`).
- Bộ xuất IFC ghi thêm mặt cắt điển hình vào bộ thuộc tính riêng `TCVN_MatCatNgang`, để tệp của dự án đọc lại dựng được 3D. Tệp của phần mềm khác không có phần này nên chỉ có tim tuyến.
- Thử tay bốn tệp mẫu buildingSMART (`IFC4.3.x-sample-models`, CC BY-ND, không đưa vào repo): cả bốn bị từ chối đúng lý do (cong đứng cung tròn, COSINECURVE). Khi đổi nhãn cong đứng sang parabol trong bản sao, ba tệp đọc được bình đồ, điểm cuối khớp tệp.
