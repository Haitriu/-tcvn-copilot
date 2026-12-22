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

## Công thức

- **Chu kỳ và chia xanh:** Webster, C0 = (1,5L + 5)/(1 − Y), xanh pha j = (C − L)·y_j/Y. Hướng chạy ở nhiều pha
  không bị tính trọn ở từng pha: y_j là nghiệm của bài toán Σ y_j nhỏ nhất sao cho mỗi hướng có đủ Σ y_j ≥ v/s trên
  các pha của nó. Thời gian tổn thất vẫn tính đủ cho mọi pha, kể cả khi có hướng chạy tiếp qua hai pha liền nhau.
- **Độ trễ nút có đèn:** HCM 2000 (Highway Capacity Manual, TRB), chương 16, d = d1 + d2 với
  d1 = 0,5C(1−λ)²/(1 − min(1, x)λ) và d2 = 900T[(x−1) + √((x−1)² + 8kIx/(cT))]. Ở đây x = v/c, c = sλ,
  k = 0,5 (đèn chu kỳ cố định), I = 1 (nút độc lập), không xét phối hợp đèn và hàng chờ có sẵn đầu thời đoạn.
- **Thời đoạn T** (`analysis_period_h`, giờ): để trống thì lấy tổng thời gian đã đếm nếu dùng `counts`; nếu nhập thẳng
  lưu lượng giờ thì giả định T = 1 giờ (chưa duyệt) và ghi vào kết quả. v = V/PHF được áp dụng suốt T, nên khi PHF < 1
  mà T dài hơn 15 phút, độ trễ gần và trên bão hòa nghiêng về phía lớn.
- **Đoạn đường, cầu vượt:** BPR.

## Đáp số tính tay của mẫu

Tính độc lập từ `request.json` theo các công thức trên (T = 1 giờ), không chạy mã; test đối chiếu mã với bảng này.

| | Trước | Sau |
|---|---|---|
| Tổng tỷ số lưu lượng Y | 0,743464 | 0,535131 |
| Chu kỳ Webster (giây) | 89,656 | 36,569 |
| Trễ A → B (giây/xe) | 31,637 | 9,503 |
| Trễ B → A | 41,402 | 12,212 |
| Trễ B → C | 22,185 | 7,001 |
| Trễ A → C | 58,004 | lên cầu |
| Trễ C → A | 58,004 | 19,115 |
| Trễ trung bình tại nút | 40,188 | 11,470 |
| Trễ trung bình toàn mạng | 40,346 | 10,065 |

Ví dụ A → B, trước: v = 900/0,9 = 1000; y = 1000/3200 = 0,3125 nhưng pha 1 do B → A quyết định,
y1 = 555,556/1700 = 0,326797. Xanh pha 1 = 77,656·0,326797/0,743464 = 34,135 giây; λ = 0,380735; c = 1218,33; x = 0,820797.
d1 = 0,5·89,656·0,619265²/(1 − 0,3125) = 25,006; d2 = 900·[−0,179203 + √(0,032114 + 4·0,820797/1218,33)] = 6,631.

**Vì sao đáp số đổi:** bản đầu dùng độ trễ Webster ba số hạng khi v/c < 1 (trễ toàn mạng 36,349 → 9,057 giây/xe) và công
thức khác khi v/c ≥ 1. Số hạng Webster tiến ra vô cùng khi v/c → 1 rồi rơi xuống ở v/c = 1, nên một thay đổi nhỏ của
dòng bão hòa có thể đảo kết luận trước/sau. HCM 2000 liên tục qua v/c = 1; ở v/c vừa phải nó cho trễ lớn hơn Webster vài
giây vì không có số hạng giảm trừ thứ ba. Chu kỳ, chia xanh và v/c của mẫu không đổi.

## Giới hạn

Khi v/c ≥ 1 kết quả có cảnh báo và phụ thuộc mạnh vào T. Nút không đèn chưa có mô hình độ trễ. Phân bổ cân bằng
(Frank–Wolfe) chỉ dành cho mạng nhỏ; định thời được tính lại giữa các vòng nên là phép lặp gần đúng, và chỉ báo hội tụ
khi cả lưu lượng lẫn định thời đã ổn định. Máy chủ từ chối yêu cầu quá nặng trước khi chạy và dừng sau 8 giây.
Kết quả không phải kết luận đạt/không đạt.
