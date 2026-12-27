# E2E Duyệt bản vẽ

Từ gốc repo, cài phụ thuộc: `uv sync --frozen`, `npm ci --prefix frontend`,
`npm ci --prefix e2e`, rồi `npm exec --prefix e2e -- playwright install chromium`
(thêm `--with-deps` khi cần thư viện hệ điều hành).

Chạy `bash e2e/run.sh` khi cổng loopback 8000 và 5173 chưa dùng.
Runner tạo SQLite, thư mục dữ liệu và tài khoản thử trong thư mục tạm; dọn khi thoát.
Không dùng khóa thật. Backend dùng Fake; trình duyệt dùng ảnh giả cho tile OSM
và chặn mọi HTTP(S) ngoài frontend cục bộ. Cài phụ thuộc có thể cần mạng;
bước chạy test không cần dịch vụ ngoài.

Fixture `tuyen_mau.xml` và `tuyen_mau.dxf` phải hiện đúng 8 và 3 dòng vi phạm.
Vẫn kiểm các nhóm vi phạm, lý trình, trình xem 2D/3D và tệp Excel.
Đặt `E2E_OUTPUT_DIR` là đường dẫn tuyệt đối nếu muốn giữ ảnh và báo cáo mẫu;
mỗi định dạng có thư mục riêng. CI không tải các ảnh lên.

`traffic.cjs` kiểm trang Giao thông: nạp ví dụ giả, đối chiếu số trên màn hình với phản hồi
`POST /traffic/estimate`, tên công thức độ trễ và thời đoạn T giả định, quá tải, phương án xấu hơn, ô trống, tệp JSON và vai viewer.
Chạy riêng với máy chủ đang mở ở cổng khác: đặt `E2E_BASE_URL` (mặc định `http://127.0.0.1:5173`).

`dxf.cjs` tải bản vẽ có tên lớp lạ, chọn tim tuyến trong các nét, rồi chạy kiểm.

`ifc.cjs` tải IFC chỉ có hình khối (bị từ chối), IFC hai tuyến (người dùng chọn) và IFC do dự án xuất (dựng 3D), rồi đặt LandXML tọa độ công trường lên bản đồ ở khung điện thoại.
Sinh tệp giả trước: `PYTHONPATH=backend uv run python docs/drawing/e2e/make_ifc_sample.py <thư mục>`, rồi đặt `E2E_IFC` là thư mục đó.

`report.cjs` mở báo cáo kiểm tra sơ bộ của hai dự án mẫu, đối chiếu số phát hiện, thử chèn script và thử khi thẻ mới bị chặn.
Đặt `E2E_OUT` để giữ bản PDF.

`pdf.cjs` đi hết luồng bình đồ PDF: báo bản quét, đọc cung tròn, đặt hai điểm, nhập trắc dọc, xác nhận
rồi thấy vi phạm bán kính. Dùng `samples/drawing/binh_do_mau_gia.pdf` (mẫu giả, sinh lại bằng `make_pdf_sample.py`).
Đặt `E2E_BASE_URL` khi web không chạy ở `http://127.0.0.1:5173`.
