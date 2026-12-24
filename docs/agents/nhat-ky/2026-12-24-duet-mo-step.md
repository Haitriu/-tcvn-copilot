# Nhật ký Duet · 24/12/2026 · Mở tệp STEP trong Xưởng 3D

- Thẻ **Khối lượng & tệp** mở được `.step` và `.stp` để đặt cạnh cầu. Đọc ngay trong trình duyệt, tệp không gửi lên máy chủ.
- Dùng `occt-import-js` 0.0.23 (OpenCascade, LGPL-2.1), để nguyên thành tệp `.wasm` riêng và chỉ tải khi mở tệp STEP. Có liên kết tới mã nguồn và giấy phép trên màn hình.
- Chạy ở luồng riêng, dừng được. Giới hạn 60 MB và 3 triệu tam giác. Tọa độ dời về gần gốc trước khi chuyển sang số 32 bit.
- Đơn vị lấy theo tệp. Đã thử hộp 12 × 3 × 2 m ghi bằng mm, m và inch, và tệp STEP của chính hệ thống. Chưa thử tệp của Revit, Tekla hay SolidWorks.
- Sửa lỗi cũ: kích thước mô hình tham chiếu từng đo sau khi xoay theo hướng cầu nên sai (hộp 12 m hiện 9,96 m).
- `deploy/nginx.conf` nén tệp tĩnh. Không nén `/api/`.
