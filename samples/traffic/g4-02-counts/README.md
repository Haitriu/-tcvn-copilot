# G4-02A: Diễn tập đối chiếu số đếm xe

Hai CSV do Dot tự tạo (CC0-1.0). Tên hướng, ngày 2099 và số đếm đều giả.
`simulated.csv` chỉ minh họa định dạng đầu ra, không được tạo bằng SUMO.

Chạy từ gốc repo:

```sh
python samples/traffic/g4-02-counts/compare_counts.py
PYTHONPATH=backend uv run pytest -q backend/tests/test_traffic_g402_count_rehearsal.py
```

Mỗi dòng là cửa sổ nửa mở 15 phút, múi giờ +07:00, cho một hướng vào–ra và
một loại xe. Ghép đúng phiên bản mạng và khóa hàng; các ngày giả được chia
trước thành tập hiệu chỉnh và đối chứng. Ô trống hoặc bản ghi thiếu không
được chuyển thành 0. MAE (sai số tuyệt đối trung bình) chỉ tính trên cặp có
đủ hai vế; báo riêng số dòng thiếu mỗi vế, và MAE là null khi không có cặp.
Bảng ghép chỉ biết các khóa có mặt trong ít nhất một CSV. Đợt thật cần danh
mục đầy đủ của mọi cửa sổ/hướng dự kiến để phát hiện khi cả hai bảng bỏ dòng.
Lệnh không có ngưỡng đạt, không thay đổi tham số và không xác nhận hiện trạng.

Đợt thật cần quyền sử dụng và sơ đồ phiên bản phân làn/pha đèn cùng thời điểm
đo, ngày đo/địa bàn, độ phủ và cách phân loại xe. Ghi nguồn, giấy phép, giờ nhận,
SHA-256; giữ byte gốc và tạo lô mới cho chuẩn hóa. G4-01 và chuyên gia vẫn cần
xác nhận mạng. Số đếm giả không dùng để đánh giá Ngã Tư Sở.
