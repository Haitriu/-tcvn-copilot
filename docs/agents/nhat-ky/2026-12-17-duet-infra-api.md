# Nhật ký Duet · API hạ tầng theo dự án (17/12/2026)

Nối S1-03 (InfraModel), S2-01 (bộ dựng cầu) và S2-03 (đặt công trình) thành API dùng được cho giao diện của Dot (S2-04, #45).

- `PUT /drawing/projects/{id}/infra`: tải mô hình hạ tầng làm bản thiết kế mới. Sai hợp đồng thì 422 và không lưu gì.
- `GET /drawing/projects/{id}/infra[?placed=true]`: đọc bản thiết kế hoặc bản đã đặt.
- `POST /drawing/projects/{id}/infra/placement`: đặt bản thiết kế lên bản đồ (cùng hai dạng `two_anchors` và `snap` của `/drawing/placement`). Luôn tính từ bản thiết kế, nên gọi lại không cộng dồn. Tải bản thiết kế mới thì phép đặt cũ bỏ.
- `GET /drawing/projects/{id}/structures/{sid}/bridge.glb[?ground_m=]`: GLB cầu, dùng bản đã đặt nếu có. Header `X-Origin-*` như `corridor.glb`, thêm `X-Build-Warnings` (mã hóa phần trăm vì có chữ có dấu). Thiếu kích thước bắt buộc thì 422 kèm lý do.
- Lưu trong kho tệp Drawing: `<dự án>/infra/<phiên bản>/{design,placed,placement}.json`. Chưa vào chỉ mục DB.
- Thử đột biến: tính phép đặt trên bản đã đặt thì test đỏ. 418 test đạt, ruff đạt.
