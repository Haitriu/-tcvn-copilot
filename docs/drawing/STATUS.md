# Duyệt Đường Drawing: tiến độ (cập nhật 15/12/2026)

> [Bắt đầu trên máy mới](../../BAT_DAU.md) · [Kế hoạch và tiêu chí nghiệm thu](ROADMAP.md)

Toàn bộ thay đổi CHƯA commit (AGENTS.md cấm agent commit). Xem bằng `git status`.

## Lịch sử sáu đợt đầu theo quy trình Trio
| Đợt | Nội dung | Kết quả |
|---|---|---|
| 1 | Hợp đồng RoadModel/Violation, API /drawing, 12 file task | cổng đạt |
| 2 | T04 hình học, T01 dữ liệu mẫu (8 lỗi gài), T02 LandXML (chống XXE) | cổng đạt |
| 3 | T07 bộ kiểm tra H/V/X, T10 phiếu Excel, /process /violations /report.xlsx | cổng đạt |
| 4 | T06 VN-2000 → WGS84 + DEM, T05 thân đường corridor.glb, luật G | cổng đạt |
| 5 | T09 trang "Duyệt bản vẽ" (Cesium/resium, OSM không cần token) | Trio dừng vì quá 20 phút (runner không build được frontend); Claude tự build + E2E thay |
| 6 | T03 đọc DXF (bình đồ), nối vào upload/process | cổng đạt |

Ngoài ra: thư viện `ezdxf shapely pyproj trimesh rasterio pymupdf pyyaml` (uv), `cesium resium vite-plugin-cesium` (npm);
Antigravity tra ngưỡng → `research/thresholds-raw.md`; `rules/cao_toc_v1.yaml` điền ngưỡng + căn cứ;
dữ liệu nền vùng Hà Nam (DEM Copernicus GLO-30, OSM) trong `samples/drawing/` (nguồn: `SOURCES.md`).

## Bằng chứng kiểm thử (15/12/2026)
- `pytest -q`: **313 passed**.
- `cd frontend && npm run build`: đạt (tsc + vite).
- E2E Playwright `e2e/e2e.cjs` (CSDL tạm, tài khoản thử): demo 1–7 đạt, 0 lỗi console.
  - `tuyen_mau.xml` → 8 vi phạm, khớp 8 lỗi gài; mọi dòng gắn nhãn "ngưỡng chưa xác minh".
  - `tuyen_mau.dxf` → 3 vi phạm bình đồ (R=180, thiếu clothoid, đoạn chêm 15 m); trắc dọc/mặt cắt bỏ qua kèm cảnh báo.
  - Ảnh: `e2e/shots/` (tổng quan, bay tới vi phạm, 3D thân đường).

## Việc CỦA BẠN trước khi dùng thật
1. **Xác minh ngưỡng**: dò từng giá trị trong `rules/cao_toc_v1.yaml` với bản gốc QCVN 117:2024/BGTVT, TCVN 5729:2012 rồi điền `verified_by`.
   Có 6 điểm mâu thuẫn giữa các văn bản (xem `research/thresholds-raw.md` mục 1.1), ví dụ V-GMAX, V-RSAG cấp 120, H-RMIN theo TCVN 4054.
   Nguồn của Antigravity là trang web thứ cấp (thuvienphapluat, studocu, scribd…), chưa phải bản gốc.
2. (Tuỳ chọn) `VITE_CESIUM_ION_TOKEN` cho ảnh vệ tinh/địa hình thật.
3. Xem diff rồi tự commit.

## Còn hạn chế
- G-CRS dùng khung bao Việt Nam thô; chưa có ranh giới tỉnh (Overpass lỗi 502 khi tải).
- DXF chỉ đọc bình đồ (layer `TIM_TUYEN`); clothoid vẽ bằng dây cung được nhận gần đúng.
- Ở mức thu nhỏ toàn tuyến, nền OSM có thể chưa kịp tải ngay (phóng to thì hiện).
- T11 (PDF), T12 (IFC): chưa làm (tuỳ chọn trong kế hoạch).

## Bàn giao điều phối cho Codex ngày 15/12/2026

Codex trực tiếp điều phối, lập trình, kiểm thử, nghiệm thu. Anti thu thập và chuẩn hóa theo [nhiệm vụ dữ liệu](ANTI.md). Chạy độc lập với Trio cũ. Phiên agy chưa khởi động được do sandbox chặn socket.

Codex đã đóng gói demo-20261215 từ nguồn sẵn có. Có 520 đối tượng đường, 78 thủy hệ, 25 khu dân cư, 57 dòng nghiên cứu ngưỡng và 6 vấn đề cần đối chiếu. Các tệp thô là đầu vào cục bộ của lô, gồm GeoJSON đã trích xuất và báo cáo thứ cấp. Chưa có phản hồi Overpass nguyên bản hay bản chính thức của tiêu chuẩn. Chưa có hai PDF đối chiếu cho T11.

## 16/12/2026 • Phản hồi thử nghiệm

- Chọn khu vực trong 8 khung nhìn cài sẵn, phóng thu, khoanh đa giác và vẽ tim tuyến. Kết quả mở lại trong phiên trình duyệt. G-ROW so thêm tim tuyến với vùng khoanh tương tác, độc lập với DEM. Vị trí mặc định chỉ dùng định hướng, không xác nhận hệ chiếu hay địa giới.
- Ảnh PNG/JPEG/WebP được dò nét cục bộ theo hai điểm chọn. Hai mốc tương ứng trên bản đồ định vị nét bằng phép đồng dạng cục bộ. Cần tự nhập số làn, bề rộng, cao độ đầu và cuối. Ảnh gốc không được gửi lên máy chủ. Chỉ lưu tọa độ và thông số đã xác nhận. Chưa hiệu chỉnh phối cảnh, nhận dạng khung tên, chữ, kết cấu cầu hoặc toàn bộ hồ sơ kỹ thuật.
- Dựng tuyến phác thảo gồm các đoạn thẳng, mặt cắt và cao độ đơn giản. Xuất DXF lớp TIM_TUYEN, MEP_LAN khi có phác thảo, LY_TRINH, CANH_BAO. GLB cần trắc dọc và mặt cắt. Mã cảnh báo nối bảng, vị trí, DXF và Excel. Phiếu Excel thêm trang phạm vi. Các ngưỡng vẫn chưa được xác minh.
- 21 nguồn chỉ mục ở sources-20261216. Bổ sung quy trình tải 6 PDF công khai ở máy được phép, chuẩn hóa theo trang và tìm câu chữ trong kho. Chưa có PDF thật nhập từ lượt này. agy chưa khởi động do bị chặn socket.
- Cần chạy thử UI với WebGL trên máy người dùng. Ưu tiên xác nhận độ chính xác hình học của tuyến dựng từ ảnh bằng hồ sơ đo thực địa và đối chiếu căn cứ.
- Kiểm thử 16/12 trên máy nguồn với uvloop đạt 320 ca, 117 cảnh báo. Ruff, npm run build và node frontend/test-trace.mjs đạt. Kiểm thử thu thập ngoại tuyến dùng PDF mô phỏng hai trang có trùng tệp và một trang cần OCR. Chưa chạy E2E bản mới.
