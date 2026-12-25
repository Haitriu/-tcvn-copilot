# Duet, 25/12/2026: tầm nhìn có xét nhà và vật cản

- Bình đồ: dò nhà trong gói hiện trạng và vật cản người dùng vẽ ở thẻ Giao cắt với vùng dây cung quét qua.
- Nhà OSM luôn chỉ là "có thể bị che", kể cả khi có chiều cao và DEM. Vật cản khai đủ cao độ mới được "bị che".
- Cao độ so với chỗ thấp nhất và cao nhất của mặt đường trong tầm nhìn yêu cầu, không so tại chỗ, vì ở đỉnh dốc mắt và vật đứng thấp hơn đỉnh.
- Đáp án test tính tay: đường thẳng, trong đường cong, đỉnh dốc, tấm mỏng 0,2 m nằm giữa hai mặt cắt, khác mốc cao độ. Sáu thử đột biến; một thử lọt lưới (chưa nhập cao độ mắt) nên đã thêm test.
- Chạy thử trên iPhone 13 giả lập với mẫu cao tốc: vẽ vật cản, đo, có dòng "Có thể bị che".
- Bản mở bằng Codespaces chưa có gói nhà của Hà Nội (dữ liệu `hn01` nằm ngoài Git), nên ở đó chỉ xét được vật cản tự vẽ.
- Chưa có: tuyến gãy góc chưa có đường cong vẫn chưa đo được trên bình đồ, gồm mẫu cầu vượt.
