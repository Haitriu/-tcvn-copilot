# S2-05 · Hồ sơ mẫu kiểm giao cắt 3D quanh Ngã Tư Sở

Hồ sơ hoàn toàn tổng hợp. Gốc hiển thị 105.82°E, 21.004°N nằm trong vùng hn01; không cần ZIP hn01 để chạy test. Không dùng dấu vết OSM hay DSM để suy ra tĩnh không, bề cao công trình hoặc tình trạng đạt chuẩn.

- `bridge.infra.json` là `InfraModel` v2 dùng được với bộ dựng cầu hiện tại. Nhịp đơn 20 m, bản mặt rộng 6 m, dày 1 m, cao độ đỉnh 6 m, dốc ngang 0. Cố ý không dựng trụ/mố để chỉ kiểm một vật thể `HN01-DEMO-BRIDGE/deck`.
- `cases.json` là dữ liệu **đầu vào**. Mỗi ca chạy riêng với cùng một bản mặt cầu. XYZ là Đông, Bắc (trừ gốc phẳng EPSG:5897 trong tệp) và cao độ tính từ mốc tổng hợp; tất cả tính bằng mét. Khi đọc GLB, giữ XY tương đối và **cộng 6 m** vào Z để đổi từ tọa độ GLB sang mốc tổng hợp. Không biến đổi Z sang hệ cao độ thật.
- `expected.json` là **đáp án độc lập do Dot lập**: từ kích thước đầu vào, hộp bản mặt là [0,20] × [-3,3] × [5,6] m. Chồng lấn mặt bằng là tích hai độ dài giao theo X/Y. Thể tích giao (nếu biết) là diện tích đó nhân độ sâu giao theo Z.
- Bốn ca: giao 3D có độ sâu 0,5 m và thể tích 2 m³; mặt bằng trùng nhưng hở đứng 2 m; mặt bằng tách rời; và mặt bằng trùng nhưng thiếu Z phải báo thiếu dữ liệu. `null` không phải 0: ở ca tách mặt bằng không đem khoảng Z ra làm tĩnh không; ở ca thiếu Z không khẳng định có hoặc không có giao 3D.

## Bàn giao S2-06

Đọc đầu vào và đáp án riêng; **không đưa đáp án vào bộ phát hiện hoặc sửa đáp án để khớp thuật toán**. Bộ kiểm của Duet có thể chuyển đầu vào sang kiểu dữ liệu nó sử dụng mà không tạo hợp đồng API mới. Kiểm đúng cặp ID, không báo va chạm cho hai ca sạch và không kết luận khi thiếu Z. Khoảng hở 2 m là kết quả hình học, không phải quyết định đạt tiêu chuẩn.

Kiểm tra ngoại tuyến chỉ để xác nhận fixture, không thay bài kiểm thuật toán S2-06:
```bash
PYTHONPATH=backend uv run pytest -q backend/tests/test_site_collision_fixture.py
```
Test dựng GLB thật để đối chiếu hộp tính trước từ kích thước, kiểm mã băm của hai tệp đầu vào và tính lại hình học hộp độc lập. Không gọi bộ phát hiện va chạm, mạng hoặc dịch vụ bên ngoài.
