# G4-03A: Ước tính phân tích trước/sau công trình (mẫu giả)

`request.json` là thân mẫu cho `POST /traffic/estimate`. Mạng lấy đúng nút, cạnh và hướng rẽ của mẫu
G4-01A (`samples/traffic/g4-01-network`, đọc được bằng `app.traffic.plainxml.network_skeleton`); số đếm có thể
gửi theo dòng như G4-02A (`interval_start`, `entry`, `exit`, `vehicle_class`, `count`) kèm `pcu_factors`.

Mọi trị số trong mẫu (năng lực đoạn, dòng bão hòa, thời gian tổn thất 4 s/pha, chu kỳ 30–120 s, PHF 0,9,
α = 0,15, β = 4, lưu lượng) là **giả định minh họa, chưa hiệu chỉnh**. Đây không phải Láng – Nguyễn Trãi hay
Ngã Tư Sở và không thay mô phỏng vi mô.

Kịch bản "có công trình" chuyển hướng rẽ A → C lên cầu vượt (`grade_separate`): hướng này thành đoạn không xung
đột tính bằng BPR, pha riêng của nó bị bỏ nên tổng thời gian tổn thất giảm. Các thao tác khác: `remove_phase`,
`set_edge_capacity`, `set_saturation_flow`.

Chạy kiểm: `PYTHONPATH=backend uv run pytest -q backend/tests/test_traffic_estimate.py`.

Giới hạn: Webster chỉ đúng khi v/c < 1 (quá bão hòa dùng xấp xỉ hàng chờ tất định và có cảnh báo); nút không
đèn chưa có mô hình độ trễ; phân bổ cân bằng (Frank–Wolfe) chỉ dành cho mạng nhỏ, định thời Webster được tính
lại giữa các vòng nên là phép lặp gần đúng. Kết quả không phải kết luận đạt/không đạt.
