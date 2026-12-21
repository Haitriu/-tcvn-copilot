# G4-01A: Mạng nút giao giả để kiểm hướng nối

Ba nhánh A/B/C và năm lượt rẽ hư cấu, không phải Ngã Tư Sở. Tọa độ phẳng
tự tạo; số làn và tốc độ chỉ là đầu vào mô phỏng. Không có dữ liệu đèn,
khảo sát, ràng buộc theo thời gian hay xác nhận kỹ sư. Tệp XML theo CC0-1.0.

## Kiểm bộ mẫu

Chạy từ gốc repo:
`PYTHONPATH=backend uv run pytest -q backend/tests/test_traffic_g401_network_fixture.py`.
Test kiểm nút, hai chiều cạnh, kết nối làn, hướng quay đầu, khóa phiên bản
và dấu hiệu nhận diện mẫu giả. Mã hướng vào/ra A/B/C dùng cùng quy ước với
bảng đếm giả G4-02A, nhưng hai mẫu không yêu cầu merge cùng lúc.

Bộ này là [SUMO PlainXML](https://sumo.dlr.de/docs/Networks/PlainXML.html),
không phải tệp mạng `.net.xml` đã biên dịch. Sau khi có bản SUMO được
phép dùng, tạo mạng trong thư mục tạm bằng `netconvert` với các tùy chọn
`--node-files`, `--edge-files`, `--connection-files` và
`--no-turnarounds`. Kiểm các cạnh/hướng trong tệp sinh ra (bỏ qua cạnh
nội bộ), đặc biệt hướng C → B không được phép xuất hiện trong mẫu. Không
coi kiểm XML là kiểm mạng biên dịch: công cụ có thể tự suy ra kết nối.

## Trước khi lập mạng thật

- Ghi rõ ngày và phạm vi sơ đồ, bản sửa tổ chức giao thông và quyền sử
  dụng. Nếu dùng OSM để phác, không dùng thẳng làm mạng nghiệm thu.
- Gắn hướng vào/ra và mã làn với bản được phép; kiểm tách mức cầu và
  mặt đất, rẽ/quay đầu theo giờ, luồng xe máy và xe buýt nếu có.
- Đối chiếu vạch phân làn, pha đèn và dòng xe với sơ đồ được xác nhận.
  Phần chưa biết phải ghi riêng, không mặc định mở và không tự sinh pha.
- Kỹ sư xác nhận phiên bản mạng trước khi ghép cùng số đếm. Kiểm riêng
  tuyến được phép và tuyến bị chặn sau khi biên dịch.
