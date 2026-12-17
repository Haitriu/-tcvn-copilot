# Gói hiện trạng ngoại tuyến v1

Đây là hợp đồng đọc giữa S1-04, việc thu thập gói S1-05 và bộ nối pipeline S1-07.
Module không tải mạng, nhập bản đồ vào kho, chọn nhà cung cấp hay dùng cao độ để kết
luận kỹ thuật.

- Manifest JSON: `schema_version: 1`, `package_id`, `bbox: [west, south, east, north]`
  (WGS84, kinh độ trước), `osm` và/hoặc `dem`.
- `osm` ánh xạ `roads`, `buildings`, `rail`, `waterways` tới GeoJSON FeatureCollection WGS84
  đã chuẩn hóa từ OSM. Không đọc XML nguồn thô trong bộ đọc này. Giữ thẻ và mã OSM trong
  GeoJSON nếu có. Cần ghi công người đóng góp OSM khi hiển thị dữ liệu OSM thật.
- Mỗi tệp phải có `path` tương đối dưới thư mục manifest, `sha256`, `source`,
  `license`, `received_at` có múi giờ; `data_at` có thể bỏ khi chưa biết ngày dữ liệu.
  Không dùng trường ngày nhận để suy ra ngày dữ liệu. Tệp trong lô phải bất biến sau khi mở.
- `dem` là GeoTIFF một dải có CRS ngang và khai báo rõ `unit: "m"`,
  `vertical_datum`, `surface` (`dtm`, `dsm` hoặc `unknown`). Nếu chưa rõ hệ cao độ,
  ghi `unknown`; module **không** quy đổi hệ cao độ. Độ phân giải dùng đơn vị CRS ngang.
- `LocalSiteProvider(Path("site.json"))` xác minh SHA-256. `read_osm` trả `None` nếu
  không có lớp, khác với lớp có mặt nhưng rỗng. `sample_dem(lon, lat)` đọc ô chứa điểm,
  trả `None` ngoài độ phủ hoặc gặp NoData, không biến thành độ cao 0. Dùng
  `FakeSiteProvider` khi kiểm bên gọi mà không cần đọc GIS.
- Manifest này mô tả các lớp mà ứng dụng đọc. S1-05 vẫn phải lập manifest kho dữ liệu
  cho `raw/` và `normalized/` theo định dạng của `archive.py verify`.
  Đặt `site.json` cạnh hai thư mục đó, trỏ tới `normalized/<mã-lô>/…`,
  để không phát sinh tệp mồ côi bên trong lô mà kho đang xác minh.
