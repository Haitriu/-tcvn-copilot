# Nhật ký Duet · 27/12/2026 · Không báo "đạt" khi thiếu dữ liệu

- Luật trắc dọc (V-) và mặt cắt (X-) chỉ đạt khi số liệu phủ hết tuyến. Trước đây trắc dọc phủ nửa tuyến vẫn đạt.
- Luật đào đắp, ranh giới, giao cắt (G-CUTFILL, G-ROW, G-CROSS) không còn đạt khi thiếu cao độ mặt đất, thiếu lớp sông
  hoặc đường, hay gói hiện trạng chưa phủ hết tuyến. Trước đây chỉ có cảnh báo, trạng thái vẫn là đạt.
- Chỗ có số liệu mà sai thì vẫn báo sai như cũ. Không đổi ngưỡng nào.
- Cầu, Xưởng 3D và IFC dùng chung một gốc với thân đường (`mesh_origin`). Trước đây trắc dọc bắt đầu muộn 100 m thì cầu
  dời đúng 100 m, kiểm giao cắt sai theo. Lỗi do một agent con rà độc lập tìm ra.
