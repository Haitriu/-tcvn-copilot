# Nhật ký Duet · 24/12/2026 · Xưởng 3D

- Phần 1 (CCR-005): cầu có hình dạng thật gồm dầm hộp, dầm chữ I, trụ nhiều cột, xà mũ, bệ, cọc, lan can.
  GLB, IFC, mặt cắt và kiểm giao cắt dùng chung một hình học. Không khai chi tiết thì dựng như cũ.
- Mẫu cầu vượt có thêm chi tiết. Mọi kích thước trong mẫu là số giả định.
- Phần 2: Xưởng 3D toàn màn hình (`frontend/src/drawing/studio`), dùng three.js, chỉ tải khi mở. Hình học vẫn do máy chủ dựng
  (`app/infra/studio.py`); ước tính uốn ở `strength.py`, đọc câu lệnh ở `words.py`, xuất tệp ở `export.py`.
- Tệp STEP đã mở thử bằng OpenCascade: không khối nào lỗi, thể tích khớp mô hình.
- Bài thử `docs/drawing/e2e/studio.cjs` chạy cả máy bàn và khung 390 px trong nhóm workflow.
- Một agent khác rà mã độc lập, tìm ra 12 lỗi và đều đã sửa. Đáng nhớ: xe tải bị tính thiếu trên cầu nhiều nhịp (đứng đúng gối),
  một yêu cầu có thể làm nghẽn máy chủ, và câu "bớt nhịp 2 đi 5 m" từng xóa cả nhịp.
