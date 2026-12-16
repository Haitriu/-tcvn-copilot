# S0-09 · Khảo sát dữ liệu Ngã Tư Sở

Ngày khảo sát: 17/12/2026 (Hà Nội). Phạm vi mẫu WGS84: 105.815–105.825°E, 20.999–21.008°N (xấp xỉ 1 × 1 km, nhỏ hơn gói `hn01` của S1-05). Chỉ đánh giá nguồn cho mô phỏng; không phải khảo sát hiện trường hay bằng chứng kiểm tra tĩnh không.

| Lớp | Bằng chứng trong phạm vi khảo sát | Giới hạn và cách dùng |
| --- | --- | --- |
| Google Photorealistic 3D Tiles | [Bảng công bố của Google](https://developers.google.com/maps/coverage), dòng VN, có Map Tiles 2D và không công bố Tiles 3D. Không kiểm tra live bằng API key. | Không chọn làm nền mặc định. Ảnh vệ tinh hoặc góc nhìn nghiêng không chứng minh có lưới 3D quang thực. Nội dung Google theo [chính sách riêng, ghi nguồn và giới hạn lưu trữ](https://developers.google.com/maps/documentation/tile/policies), không đưa vào `raw` hoặc gói ngoại tuyến. |
| Nhà 3D từ OpenStreetMap (phương án OSM Buildings) | 1.105 way footprint khép kín có `building` trong mẫu theo tâm gần đúng; 16 có `height`, 16 có `building:levels`, tổng không trùng 28 (2,5%). | Có footprint để dựng khối biểu diễn, chưa đo được tỷ lệ bao phủ so với số nhà thật. Không kiểm tra máy chủ OSM Buildings, không khẳng định có 3D tiles dựng sẵn. Nhãn rõ chiều cao chưa biết; khối giả định nếu được duyệt chỉ dùng minh họa. |
| Metro 2A | Bốn way có `railway=subway`, `ref=T2A`, `bridge=viaduct`, `layer=2`: [684352030](https://www.openstreetmap.org/way/684352030), [684352031](https://www.openstreetmap.org/way/684352031), [1120703706](https://www.openstreetmap.org/way/1120703706), [1120703707](https://www.openstreetmap.org/way/1120703707). Hai relation tuyến trong bản trích: 9684066 và 9684072. | Hiển thị tim hai đường ray, không suy ra cao độ từ `layer=2`; bốn way không có `height` hoặc `ele`. `railway=subway` là loại tuyến metro chứ không nói đoạn này chạy ngầm. Đối chiếu tên ga Láng với [sổ tay của Hanoi Metro](https://hanoimetro.net.vn/wp-content/uploads/2016/01/S%E1%BB%95-tay-h%C6%B0%E1%BB%9Bng-d%E1%BA%ABn-h%C3%A0nh-kh%C3%A1ch-s%E1%BB%AD-d%E1%BB%A5ng-d%E1%BB%8Bch-v%E1%BB%A5-tuy%E1%BA%BFn-%C4%90S%C4%90T-s%E1%BB%91-2A-C%C3%A1t-Linh-H%C3%A0-%C4%90%C3%B4ng-1.pdf#page=21), không nhập hình từ sổ tay. |
| Sông Tô Lịch | [Way 332762598](https://www.openstreetmap.org/way/332762598) có `waterway=river`, `name=Sông Tô Lịch`, không có `width` hoặc `depth`. [Thông tin quy hoạch của Hà Nội](https://qhkt.hanoi.gov.vn/xem-chi-tiet-tim-kiem/-/asset_publisher/RnsUM9DiWKWJ/content/cong-bo-quy-hoach-chi-tiet-hai-ben-song-to-lich?_101_INSTANCE_RnsUM9DiWKWJ_viewMode=view) xác nhận phạm vi Cầu Mới–Ngã Tư Sở. | Dùng tim sông để định vị tương đối; không dùng thay bờ sông, mặt cắt, cao độ nước hay phạm vi pháp lý. |

![Sơ đồ khảo sát footprint, metro và tim sông từ bản trích OSM](ngatu-so-osm.svg)

Ảnh đối chiếu bối cảnh: [Ngã Tư Sở, 09/07/2022](https://commons.wikimedia.org/wiki/File:Ng%C3%A3_T%C6%B0_S%E1%BB%9F_2022-07-09_05.jpg), Ltn12345, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/), liên kết ảnh gốc không chỉnh sửa. Ảnh lịch sử chỉ để nhận diện nút, không thay ảnh hiện trạng hoặc chứng minh độ phủ 3D.

## Bản trích và phương pháp

- `source`: [OSM Map API, bbox 105.815,20.999,105.825,21.008](https://api.openstreetmap.org/api/0.6/map?bbox=105.815,20.999,105.825,21.008).
- `license`: [ODbL 1.0 · © OpenStreetMap contributors](https://www.openstreetmap.org/copyright). Giữ ghi công trên sơ đồ và khi hiển thị. Khi phát hành cơ sở dữ liệu dẫn xuất, tuân thủ điều kiện chia sẻ tương tự của ODbL.
- `received_at`: `2026-12-16T23:04:32Z`. `sha256`: `276bf8c6dc7e417f90c5b291093b315b96d304c52f6318c8ea31fc634dea4f6c`. Bản XML gốc giữ nguyên trong lô khảo sát ngoài Git; không thêm vào runtime.
- Đếm way khép kín có `building`, bỏ `no` và `construction`. Lấy trung bình tọa độ các đỉnh không lặp để gán vào lưới 20 × 20; chỉ đếm tâm nằm trong cửa sổ. Không đếm multipolygon hay `building:part` riêng, không coi các way là kiểm kê nhà. Chỉ kiểm tra sự hiện diện của thẻ chiều cao/số tầng, không xác nhận giá trị. Sơ đồ cắt các đường metro và sông tại ranh mẫu.

## Cần quyết định ở #10

Đề xuất **dùng footprint OSM để dựng khối minh họa**, đánh dấu nhà thiếu cao độ; không bật Google Tiles và không tính va chạm kỹ thuật từ khối ước lượng. Nếu bản demo cần chiều cao thật hoặc cần nghiệm thu tĩnh không, chờ nguồn đo đạc/mô hình có giấy phép và được kỹ sư xác nhận. Chưa chọn nguồn, mua dịch vụ hay tích hợp nhà cung cấp.
