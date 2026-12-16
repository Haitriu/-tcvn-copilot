# Duyệt Đường Drawing — Kế hoạch sprint 5 giờ

> Phân công hiện hành theo [ANTI.md](ANTI.md). Codex phụ trách điều phối, mã và kiểm thử. Các vai trò trong kế hoạch ban đầu bên dưới chỉ để tham khảo.

Dec 14, 2026 · @haitrieu

## Tóm tắt

**Trong 5 giờ, mục tiêu khả thi là một bản demo chạy trọn một luồng, không phải hệ thống hoàn chỉnh.** Luồng đó là: upload bản vẽ một đoạn cao tốc → hệ thống đọc tim tuyến, trắc dọc, mặt cắt ngang → dựng mô hình 3D đặt đúng vị trí trên bản đồ → chạy bộ luật hình học theo QCVN/TCVN → tô đỏ chỗ sai trên bản đồ 2D, mô hình 3D và phiếu báo cáo.

Đọc mọi loại bản vẽ (scan PDF, DWG bất kỳ, BIM đầy đủ) là việc nhiều tháng. Bản kế hoạch này cắt phạm vi để 5 giờ cho ra một thứ **demo được, đúng về kỹ thuật và mở rộng được**, thay vì nhiều tính năng làm dở.

**"Xong" sau 5 giờ nghĩa là:**

- [ ] Upload file LandXML hoặc DXF của một đoạn tuyến mẫu, hệ thống đọc ra tim tuyến, trắc dọc, mặt cắt ngang điển hình.
- [ ] Tuyến hiện đúng vị trí trên bản đồ (chuyển VN-2000 → WGS84), xem được 2D và 3D trên nền địa hình.
- [ ] Dựng được thân đường 3D (mặt đường, lề, taluy) từ 3 thành phần trên.
- [ ] Chạy ít nhất 8 luật hình học + 2 luật theo vị trí địa lý; mỗi sai phạm có lý trình, giá trị đo, giá trị yêu cầu, điều khoản căn cứ.
- [ ] Bấm vào một sai phạm thì bản đồ và camera 3D bay tới đúng chỗ đó.
- [ ] Xuất phiếu kiểm tra (Excel hoặc PDF).
- [ ] Có bộ dữ liệu mẫu gài sẵn lỗi, và bộ test tự động bắt đủ các lỗi đó.

**Các giả định tôi đã đặt** (bạn sửa nếu sai):

1. "Anti" là Google Antigravity, giao phần kiểm thử trên trình duyệt và nghiên cứu.
2. Chưa có sẵn bản vẽ thật của dự án. Vì vậy giờ đầu tiên phải tự sinh dữ liệu mẫu có lỗi gài sẵn; có file thật thì thay vào sau.
3. Phạm vi là kiểm tra **hình học tuyến và mặt cắt ngang** theo [QCVN 117:2024/BGTVT](https://thuvienphapluat.vn/TCVN/Giao-thong/QCVN-117-2024-BGTVT-Duong-bo-cao-toc-921300.aspx), là quy chuẩn bắt buộc về đường bộ cao tốc ban hành theo Thông tư 57/2024/TT-BGTVT, cùng TCVN 5729:2012 và TCVN 4054:2005. Chưa kiểm kết cấu áo đường, thoát nước, cầu.
4. Chạy trên máy cá nhân, không cần GPU; dùng một API LLM (Claude) cho phần đọc chữ và ghi chú trên bản vẽ.

**Lưu ý quy chuẩn:** QCVN 115:2024 [đã bị QCVN 117:2024 thay thế](https://thuvienphapluat.vn/van-ban/Giao-thong-Van-tai/Thong-tu-57-2024-TT-BGTVT-Quy-chuan-ky-thuat-quoc-gia-duong-bo-cao-toc-635197.aspx) từ 01/01/2025. Bộ luật phải trích từ QCVN 117, không phải 115.

## Phạm vi MVP và kịch bản demo

**Kịch bản demo 3 phút (cả hệ thống làm việc để chạy được kịch bản này):**

1. Người dùng mở web, chọn "Dự án mới", chọn hệ tọa độ (VN-2000, kinh tuyến trục của tỉnh), cấp tốc độ thiết kế (ví dụ 100 km/h).
2. Kéo thả file `tuyen_mau.xml` (LandXML) hoặc `tuyen_mau.dxf`.
3. Sau 10–20 giây, tuyến hiện trên bản đồ vệ tinh đúng vị trí, có lý trình Km.
4. Bấm "3D": thân đường 3D nằm trên nền địa hình, đoạn đào/đắp nhìn thấy được.
5. Panel bên phải liệt kê sai phạm, ví dụ "Km 2+350: bán kính đường cong nằm R = … m < R tối thiểu … m (QCVN 117:2024, mục …)".
6. Bấm một dòng: camera bay tới, đoạn sai tô đỏ trên cả 2D và 3D, có nhãn giá trị đo / yêu cầu.
7. Bấm "Xuất phiếu": tải về file Excel.

### Đầu vào: chấp nhận gì trong 5 giờ

| Định dạng | Chứa gì | Trong MVP | Cách đọc |
| --- | --- | --- | --- |
| **LandXML 1.2** (xuất từ Civil 3D, OpenRoads, Nova-TDN…) | Tim tuyến (đoạn thẳng, cong tròn, clothoid), trắc dọc (PVI + đường cong đứng), mặt cắt ngang | **Có — đường chính**, vì dữ liệu đã có cấu trúc, chính xác | lxml tự viết, tham khảo [landxml\_parser](https://github.xiaohuzi123231346.workers.dev/mac999/landxml_parser) |
| **DXF** (từ DWG) | Bình đồ dạng polyline/arc theo layer | **Có — bình đồ**, người dùng chọn layer tim tuyến | ezdxf; DWG đổi sang DXF bằng ODA File Converter |
| **IFC 4.3** (IfcAlignment) | Tuyến + mô hình BIM 3D | **Có nếu kịp** — chỉ hiển thị mô hình, chưa kiểm | IfcOpenShell → glTF. Lưu ý: hỗ trợ hình học alignment của IfcOpenShell [vẫn đang hoàn thiện ở v0.8](https://wiki.osarch.org/ifc-industry-foundation-classes-ifc-alignment/) |
| **PDF vector** (in từ CAD) | Đường nét + chữ | **Mức tối thiểu**: đọc khung tên, ghi chú, bảng yếu tố cong bằng LLM | PyMuPDF + Claude vision |
| PDF scan / ảnh chụp | Ảnh raster | **Không** — để giai đoạn 2 | — |

**Bản đồ nền:** có sẵn bản đồ vệ tinh, OpenStreetMap và địa hình toàn cầu (DEM \~30 m), không cần upload. Cho phép upload thêm lớp GeoJSON/KML (ranh giới giải phóng mặt bằng, quy hoạch) để đối chiếu.

### Không làm trong 5 giờ (ghi rõ để agent không tự mở rộng)

- Đọc bản vẽ scan, nhận dạng hình vẽ tự do bằng thị giác máy tính.
- Kiểm tra kết cấu áo đường, thoát nước, nút giao, cầu, hầm.
- Đăng nhập nhiều người dùng, phân quyền, lưu dự án lâu dài.
- Chỉnh sửa bản vẽ trên web.

## Nguyên lý: tái tạo 3D từ bản vẽ 2D

**Một con đường 3D được xác định hoàn toàn bởi ba bản vẽ 2D mà hồ sơ thiết kế nào cũng có:** bình đồ cho X, Y theo lý trình; trắc dọc cho cao độ Z theo lý trình; mặt cắt ngang cho hình dạng thân đường hai bên tim. "Quét" mặt cắt ngang dọc theo đường cong 3D (tim tuyến + cao độ) là ra thân đường 3D (corridor). Đây là cách Civil 3D và OpenRoads dựng mô hình, nên tái tạo theo cách này là đúng chuẩn ngành, không cần AI đoán hình.

*Diagram: Ba bản vẽ 2D đủ để dựng lại thân đường 3D (Tái tạo 3D · 3 bản vẽ + DEM → thân đường)*

Bình đồ và trắc dọc gộp thành tim tuyến 3D; mặt cắt ngang quét dọc tim tuyến; DEM chỉ dùng để biết taluy dừng ở đâu.

**Thuật toán dựng thân đường (module `corridor`):**

1. Lấy mẫu lý trình mỗi 5 m (dày hơn trong đường cong).
2. Tại mỗi lý trình s: tính điểm tim (X, Y) và hướng tiếp tuyến từ bình đồ; cao độ Z từ trắc dọc; siêu cao (độ nghiêng ngang) từ bảng siêu cao nếu có.
3. Đặt mặt cắt ngang điển hình vuông góc với tiếp tuyến, xoay theo siêu cao.
4. Lấy cao độ mặt đất tự nhiên từ DEM; vươn taluy đào/đắp theo độ dốc mái đến khi gặp mặt đất.
5. Nối các mặt cắt liên tiếp thành lưới tam giác, chia nhóm (mặt đường, lề, dải phân cách, taluy), xuất glTF (.glb).
6. Chuyển tọa độ VN-2000 → WGS84 để đặt mô hình lên bản đồ.

**Hệ tọa độ:** bản vẽ Việt Nam thường dùng VN-2000 múi chiếu 3° theo kinh tuyến trục của từng tỉnh. EPSG có sẵn mã cho các múi này, ví dụ [EPSG:9207 VN-2000 / TM-3 104-30](https://epsg.io/9207-5194) kèm tham số chuyển đổi sang WGS84, và [EPSG:3405](https://epsg.io/3405) cho UTM múi 48N. Backend dùng pyproj với mã EPSG; giao diện cho chọn tỉnh để tự điền kinh tuyến trục. **Nếu chọn sai múi, tuyến có thể lệch hàng trăm mét**, nên cần thêm bước kiểm tra tự động: tuyến phải nằm trên đất liền Việt Nam, nếu không thì cảnh báo.

### Mô hình dữ liệu chung: `RoadModel`

Mọi bộ đọc file đều xuất ra **cùng một schema JSON**. Module 3D, module kiểm tra và giao diện chỉ đọc schema này, không đọc file gốc. Đây là hợp đồng quan trọng nhất: Claude Code chốt nó trong 30 phút đầu, sau đó các nhánh code song song mới không dẫm lên nhau.

```json
{
  "project": {"name": "Doan mau", "crs": "EPSG:9207", "design_speed_kmh": 100,
              "road_class": "cao_toc", "terrain": "dong_bang"},
  "alignment": {
    "start_station": 0.0,
    "horizontal": [
      {"type": "line",   "sta_start": 0,   "length": 420.5, "start": [x, y], "bearing_deg": 35.2},
      {"type": "spiral", "sta_start": 420.5, "length": 120, "A": 350},
      {"type": "arc",    "sta_start": 540.5, "length": 310, "radius": 650, "dir": "left"}
    ],
    "vertical": [
      {"sta": 0, "elev": 12.40},
      {"sta": 800, "elev": 18.90, "curve_length": 200, "curve_type": "parabola"}
    ],
    "superelevation": [{"sta": 420.5, "left_pct": -2.0, "right_pct": -2.0}]
  },
  "typical_sections": [
    {"sta_from": 0, "sta_to": 5000,
     "elements": [
       {"name": "lan_xe", "side": "both", "count": 2, "width": 3.75, "slope_pct": -2.0},
       {"name": "lan_dung_khan_cap", "side": "both", "width": 3.0},
       {"name": "dai_phan_cach", "side": "center", "width": 3.0}],
     "cut_slope": "1:1", "fill_slope": "1:1.5"}
  ],
  "source": {"file": "tuyen_mau.xml", "format": "landxml",
             "warnings": ["Không có bảng siêu cao, dùng mặc định"]}
}
```

Các số trong ví dụ chỉ để minh họa cấu trúc, không phải giá trị tiêu chuẩn. Schema định nghĩa bằng Pydantic v2 trong `packages/schema`, xuất JSON Schema sang TypeScript cho frontend.

## Kiến trúc hệ thống và công nghệ

**Một backend Python (FastAPI) và một frontend React dùng CesiumJS cho cả bản đồ 2D lẫn 3D.** Không dùng cơ sở dữ liệu: mỗi dự án là một thư mục trên đĩa chứa file gốc, `road_model.json`, `corridor.glb`, `violations.json`. Thiết kế này giảm công dựng hạ tầng xuống gần bằng 0, để dành 5 giờ cho phần lõi.

*Diagram: Mọi module chỉ đọc RoadModel, không đọc file gốc (Kiến trúc · frontend, API, pipeline 5 bước)*

Bộ kiểm tra (tô màu) là phần tạo giá trị; Claude API chỉ phục vụ bước đọc file, không tham gia quyết định đạt/không đạt.

### Công nghệ chốt (agent không tự đổi)

| Lớp | Chọn | Lý do |
| --- | --- | --- |
| Backend | Python 3.12, FastAPI, Pydantic v2, quản lý gói bằng uv | Thư viện hình học và CAD mạnh nhất nằm bên Python |
| Đọc file | lxml (LandXML), ezdxf (DXF), PyMuPDF (PDF), ifcopenshell (IFC, tùy chọn) | Chính thống, ổn định |
| Hình học | numpy, shapely, pyproj, trimesh (xuất .glb) | Đủ cho clothoid, lấy mẫu, lưới tam giác |
| Địa hình | rasterio + DEM Copernicus GLO-30, tải sẵn 1–2 ô cho vùng demo | Không phụ thuộc mạng lúc demo |
| LLM | Claude API (đọc khung tên, ghi chú PDF, viết diễn giải sai phạm) | Không dùng LLM để quyết định đạt/không đạt |
| Báo cáo | openpyxl (Excel) | Nhanh, đúng thói quen ngành |
| Frontend | Vite + React + TypeScript, CesiumJS (qua resium), Tailwind | Cesium có sẵn địa hình, ảnh vệ tinh, glTF đặt theo tọa độ, chế độ 2D/3D trong một engine |
| Nền bản đồ | Cesium ion (token miễn phí) cho địa hình + ảnh vệ tinh; dự phòng OpenStreetMap + ellipsoid | Có phương án khi không có token |
| Test | pytest (backend), Vitest (frontend), Playwright (E2E) | Antigravity chạy E2E trên trình duyệt |

### Cấu trúc repo

```text
tcvn-drawing/
├── AGENTS.md              # luật chung cho mọi agent (nguồn sự thật duy nhất)
├── CLAUDE.md              # "@AGENTS.md" + vai trò trưởng dự án
├── .agents/rules/         # luật cho Antigravity, trỏ về AGENTS.md
├── docs/
│   ├── PLAN.md            # bản kế hoạch này (xuất Markdown)
│   ├── contracts/         # road_model.schema.json, violation.schema.json, openapi.yaml
│   ├── tasks/             # 1 file / task: T01-landxml-parser.md ...
│   └── research/          # báo cáo của Antigravity, có nguồn
├── rules/
│   └── cao_toc_v1.yaml    # bộ luật, mỗi luật có trích dẫn điều khoản
├── samples/
│   ├── tuyen_mau.xml / .dxf
│   └── expected_violations.json   # đáp án lỗi gài sẵn
├── backend/
│   ├── app/{api, schema, parsers, geometry, corridor, checks, geo, report}
│   └── tests/
├── frontend/src/{map, viewer, panels, api}
└── e2e/                   # Playwright
```

**Phân chia file để chạy song song:** mỗi task chỉ được sửa trong thư mục của module mình. `schema/`, `docs/contracts/` và `rules/` chỉ Claude Code được sửa; Codex cần đổi hợp đồng thì mở yêu cầu, không tự sửa.

## Đặc tả module và hợp đồng API

**Mỗi module có đầu vào, đầu ra và một điều kiện "xong" kiểm chứng được bằng test.** Claude Code copy mỗi dòng thành một file `docs/tasks/Txx-*.md` rồi giao cho Codex. Không có test pass thì chưa được merge.

| ID | Module | Đầu vào → Đầu ra | Xong khi | Phụ trách |
| --- | --- | --- | --- | --- |
| T00 | Khung repo + schema | — → repo chạy được, `RoadModel` + `Violation` (Pydantic), OpenAPI stub | `uv run pytest` và `pnpm dev` chạy; schema xuất ra `docs/contracts/` | Claude Code |
| T01 | Sinh dữ liệu mẫu | Tham số tuyến → `tuyen_mau.xml`, `tuyen_mau.dxf`, `expected_violations.json` | File mở được bằng ezdxf/lxml; có ≥ 6 lỗi gài sẵn với lý trình biết trước | Codex |
| T02 | Parser LandXML | `.xml` → `RoadModel` | Đọc đúng số yếu tố, bán kính, lý trình của file mẫu; sai số vị trí < 1 cm | Codex |
| T03 | Parser DXF | `.dxf` + tên layer tim tuyến → `RoadModel` (chỉ bình đồ; trắc dọc nhập bằng bảng) | Nhận ra đoạn thẳng và cung tròn, tính đúng bán kính | Codex |
| T04 | Hình học tuyến | `RoadModel` → hàm `point_at(sta)`, `tangent_at`, `elev_at`, `grade_at`, `curvature_at` | Test so với nghiệm giải tích của cung tròn, clothoid, parabol đứng | Codex |
| T05 | Corridor 3D | `RoadModel` + DEM → `corridor.glb` + `cut_fill.json` | File .glb mở được; tại 3 lý trình kiểm tra, cao độ tim khớp trắc dọc ± 1 cm | Codex |
| T06 | Chuyển tọa độ + DEM | VN-2000 (EPSG) ↔ WGS84; tra cao độ DEM | Sai số so với điểm chuẩn < 1 m; cảnh báo khi tuyến rơi ra ngoài Việt Nam | Codex |
| T07 | Bộ kiểm tra | `RoadModel` + `rules/cao_toc_v1.yaml` → `Violation[]` | Bắt đủ 100% lỗi trong `expected_violations.json`, không báo sai trên tuyến mẫu "sạch" | Codex |
| T08 | API | Ghép T02–T07 thành các endpoint bên dưới | Test API end-to-end với file mẫu | Claude Code |
| T09 | Frontend bản đồ + 3D | API → Cesium: tuyến, nhãn Km, glb, marker sai phạm, bay camera | Antigravity chạy kịch bản demo bước 1–7 không lỗi | Codex |
| T10 | Xuất phiếu | `Violation[]` → Excel | File mở được, đủ cột, số dòng = số sai phạm | Codex |
| T11 | Đọc PDF bằng LLM (nếu kịp) | PDF bản vẽ → khung tên, cấp đường, bảng yếu tố cong (JSON) | Trích đúng trên 2 PDF mẫu | Codex |
| T12 | Hiển thị IFC (nếu kịp) | `.ifc` → `.glb` đặt lên bản đồ | Mô hình hiện đúng vị trí | Codex |

### API

| Method | Endpoint | Chức năng |
| --- | --- | --- |
| `POST` | `/projects` | Tạo dự án: tên, mã EPSG, tốc độ thiết kế, địa hình |
| `POST` | `/projects/{id}/files` | Upload bản vẽ; trả về loại file đã nhận ra và cảnh báo |
| `POST` | `/projects/{id}/process` | Chạy parse → corridor → kiểm tra; trả về trạng thái |
| `GET` | `/projects/{id}/model` | `RoadModel` + tim tuyến dạng GeoJSON (WGS84) + cọc Km |
| `GET` | `/projects/{id}/corridor.glb` | Mô hình 3D + ma trận đặt vị trí |
| `GET` | `/projects/{id}/violations` | Danh sách sai phạm |
| `GET` | `/projects/{id}/report.xlsx` | Phiếu kiểm tra |
| `POST` | `/projects/{id}/layers` | Upload lớp đối chiếu GeoJSON/KML |

### Schema `Violation`

```json
{
  "id": "V-012",
  "rule_id": "H-RMIN",
  "title": "Bán kính đường cong nằm nhỏ hơn tối thiểu",
  "severity": "high | medium | low | info",
  "sta_from": 2350.0, "sta_to": 2660.0,
  "measured": {"value": 0, "unit": "m"},
  "required": {"op": ">=", "value": 0, "unit": "m"},
  "citation": {"doc": "QCVN 117:2024/BGTVT", "clause": "…", "table": "…"},
  "geometry": {"type": "LineString", "coordinates": [[106.1, 21.0, 15.2]]},
  "explanation": "Diễn giải ngắn, có thể do LLM viết từ các trường trên",
  "confidence": "rule | needs_review"
}
```

**Quy tắc bắt buộc:** kết luận đạt/không đạt luôn do code so số, không do LLM. LLM chỉ được viết trường `explanation` và đọc chữ trên bản vẽ.

## Bộ luật kiểm tra v1

**V1 gồm 10 luật hình học và 4 luật theo vị trí địa lý, tất cả đều là phép so số có thể kiểm chứng.** Bảng dưới cố ý **không ghi giá trị ngưỡng**. Việc đầu tiên của Antigravity là trích giá trị từ QCVN 117:2024/BGTVT (ưu tiên, bắt buộc) và TCVN 5729:2012 theo từng cấp tốc độ thiết kế, kèm số mục và số bảng. Sau đó **bạn hoặc chuyên gia dò lại từng số với bản gốc** trước khi demo. Một con số sai ở đây sẽ làm hỏng cả ý nghĩa sản phẩm.

### Luật hình học

| Mã | Kiểm tra | Cách đo từ `RoadModel` | Mức |
| --- | --- | --- | --- |
| H-RMIN | Bán kính đường cong nằm ≥ tối thiểu (theo siêu cao áp dụng) | `radius` của từng yếu tố `arc` | Cao |
| H-SPIRAL | Có đường cong chuyển tiếp khi R nhỏ hơn ngưỡng; chiều dài ≥ tối thiểu | Có yếu tố `spiral` liền kề, `length` | Cao |
| H-TANGENT | Đoạn thẳng chêm giữa hai đường cong đủ dài (cùng chiều / ngược chiều) | `length` của `line` nằm giữa hai `arc` | Trung bình |
| H-SE | Siêu cao không vượt tối đa, phù hợp bán kính | `superelevation` so với R | Trung bình |
| V-GMAX | Độ dốc dọc ≤ tối đa | Chênh cao / chiều dài giữa hai PVI | Cao |
| V-GLEN | Chiều dài dốc (không quá dài khi dốc lớn, không quá ngắn) | Khoảng cách giữa hai PVI | Trung bình |
| V-RCREST / V-RSAG | Bán kính đường cong đứng lồi / lõm ≥ tối thiểu | R = L / | Δg |
| X-LANE | Bề rộng làn xe ≥ quy định | `typical_sections.elements` | Cao |
| X-COUNT | Số làn xe ≥ tối thiểu của cao tốc | `count` của `lan_xe` | Cao |
| X-SHOULDER / X-MEDIAN | Làn dừng khẩn cấp, dải phân cách đủ rộng | `width` của từng yếu tố | Trung bình |

Tầm nhìn và phối hợp tuyến bình đồ – trắc dọc để giai đoạn 2, vì cần tính toán phức tạp hơn.

### Luật theo vị trí địa lý (điểm khác biệt so với kiểm tra trên giấy)

| Mã | Kiểm tra | Dữ liệu | Mức |
| --- | --- | --- | --- |
| G-CRS | Tuyến sau khi chuyển tọa độ nằm trong tỉnh đã khai báo | Ranh giới tỉnh | Cao (thường là chọn sai múi chiếu) |
| G-CUTFILL | Chiều cao đắp / sâu đào vượt ngưỡng cần thiết kế đặc biệt | Cao độ thiết kế − DEM | Cần xem xét |
| G-ROW | Thân đường (tới chân taluy) vượt ra ngoài ranh giới mặt bằng đã upload | Lớp GeoJSON/KML người dùng | Cao |
| G-CROSS | Tuyến cắt sông, đường hiện hữu, khu dân cư mà hồ sơ không có công trình vượt | OpenStreetMap (tải trước cho vùng demo) | Cần xem xét |

DEM \~30 m chỉ đủ để cảnh báo sơ bộ. Phiếu kiểm tra ghi rõ điều này, và G-CUTFILL luôn mang nhãn `needs_review`.

### Định dạng file luật

```yaml
- id: H-RMIN
  title: Bán kính đường cong nằm nhỏ hơn tối thiểu
  applies_to: {road_class: cao_toc}
  check: horizontal_radius_min
  thresholds:            # theo tốc độ thiết kế (km/h); ĐỂ TRỐNG cho Antigravity điền
    "120": null
    "100": null
    "80":  null
  unit: m
  severity: high
  citation: {doc: "QCVN 117:2024/BGTVT", clause: null, table: null}
  verified_by: null      # tên người đã dò với bản gốc
```

Bộ kiểm tra **từ chối chạy** luật nào có `verified_by: null` trong chế độ bình thường; chỉ chạy khi bật cờ `--allow-unverified` (dùng lúc phát triển), và khi đó sai phạm mang nhãn "ngưỡng chưa xác minh".

## Phân vai và quy trình phối hợp

**Ba agent không nói chuyện trực tiếp với nhau; chúng giao tiếp qua file trong repo và qua git.** Claude Code giữ hợp đồng và quyền merge. Codex viết code theo task. Antigravity nghiên cứu và kiểm thử trên trình duyệt. Bạn là người duyệt ở các cổng kiểm tra.

| Vai | Làm | Không được làm | File đọc đầu tiên |
| --- | --- | --- | --- |
| **Claude Code — trưởng dự án** | Dựng khung (T00); viết `AGENTS.md`, hợp đồng trong `docs/contracts/`, task trong `docs/tasks/`; review và merge; ghép API (T08); sửa lỗi tích hợp; cập nhật `docs/STATUS.md` mỗi 30 phút | Không tự viết module đã giao Codex (trừ khi Codex kẹt quá 20 phút); không nới phạm vi | `CLAUDE.md` → `AGENTS.md` → `docs/PLAN.md` |
| **Codex — lập trình** | Mỗi task một nhánh `feat/Txx` (mỗi nhánh một git worktree riêng để chạy 2–3 phiên song song); viết test trước từ mục "Xong khi"; chỉ sửa trong thư mục được phép; báo kết quả test khi xong | Không sửa `schema/`, `docs/contracts/`, `rules/`; không thêm thư viện ngoài danh sách | `AGENTS.md` → file task được giao |
| **Antigravity — nghiên cứu + kiểm thử** | (1) Trích ngưỡng từ QCVN/TCVN vào `docs/research/thresholds.md` có số mục, số bảng, link; (2) kiểm dữ liệu mẫu có hợp lý về kỹ thuật không; (3) chạy kịch bản demo bằng browser agent, chụp màn hình, ghi lỗi vào `docs/bugs/` | Không sửa code ứng dụng; không tự điền ngưỡng vào `rules/` mà đề xuất để Claude Code đưa vào | `.agents/rules/` → `AGENTS.md` |
| **Bạn — chủ dự án** | Duyệt 4 cổng; dò ngưỡng với bản gốc QCVN; cấp token (Claude API, Cesium ion); quyết khi có tranh chấp | — | `docs/STATUS.md` |

**Antigravity:** luật cấp workspace đặt trong [`.agents/rules/<tên>.md`](https://rkalani1.github.io/agent-builder-field-guide/platforms/antigravity/), nên tạo một file ngắn trỏ về `AGENTS.md` để cả ba agent cùng một bộ luật. Phần kiểm thử dùng [browser subagent](https://antigravity.google/docs/browser?pubdate=20251119): agent tự mở `localhost` trong trình duyệt tích hợp và tái hiện lỗi.

### Vòng đời một task

1. Claude Code tạo `docs/tasks/Txx-<tên>.md` gồm: mục tiêu, đầu vào/đầu ra, file được sửa, tiêu chí "Xong khi", lệnh test. Trạng thái `todo`.
2. Bạn dán prompt Codex kèm tên task. Codex đổi trạng thái `doing`, làm trên nhánh `feat/Txx`.
3. Codex xong: test xanh, đổi `review`, ghi tóm tắt + output test vào cuối file task.
4. Claude Code review (dùng subagent review nếu cần), chạy toàn bộ test, merge vào `main`, đổi `done`. Không đạt thì ghi nhận xét, trả về `doing`.
5. Antigravity chạy lại kịch bản E2E sau mỗi lần merge vào `main`; lỗi ghi `docs/bugs/Bxx.md` (bước tái hiện, ảnh, kỳ vọng/thực tế). Claude Code biến bug thành task.

**Quy tắc chống vỡ khi chạy song song:** hợp đồng đóng băng sau cổng 1; mỗi task chỉ đụng thư mục của mình; commit nhỏ, merge sớm; `main` luôn chạy được.

## Lịch 5 giờ

**Chạy 3 phiên Codex song song, giữa các giai đoạn có 4 cổng kiểm tra.** Không qua cổng thì cắt phạm vi theo bảng cắt giảm ở phần cuối, không kéo dài thời gian. Các ô nét đứt là việc chỉ làm nếu còn thời gian.

*Diagram: Ba luồng Codex chạy song song giữa bốn cổng kiểm tra (Lịch 5 giờ · 5 luồng, 4 cổng)*

T07 (bộ kiểm tra) phụ thuộc T04 (hình học), nên Codex B phải xong T04 trước 1:15. Frontend (T09) bắt đầu bằng dữ liệu giả từ hợp đồng API, không chờ backend.

### Cổng kiểm tra (bạn duyệt)

| Cổng | Mốc | Điều kiện qua | Nếu trượt |
| --- | --- | --- | --- |
| 1 · Chốt hợp đồng | 0:30 | Repo chạy; `RoadModel`, `Violation`, OpenAPI đã commit; 12 file task có sẵn | Dừng mọi việc khác tới khi xong, vì mọi thứ phụ thuộc vào đây |
| 2 · Backend chạy trọn | 2:00 | `POST /process` với file LandXML mẫu trả về đủ sai phạm gài sẵn; ngưỡng đã có nguồn | Bỏ T03 DXF, chỉ giữ LandXML |
| 3 · Demo chạy | 3:30 | Antigravity chạy kịch bản demo bước 1–7 trên trình duyệt không lỗi nghiêm trọng | Bỏ taluy và DEM trong 3D, chỉ dựng mặt đường; bỏ T11, T12 |
| 4 · Đóng băng | 4:30 | Không còn lỗi nghiêm trọng; bạn đã dò ngưỡng với bản gốc | Chỉ sửa lỗi, không thêm tính năng |

**30 phút cuối:** diễn tập demo 2 lần, quay video dự phòng (phòng khi mạng hoặc token lỗi lúc trình bày), viết README cách chạy và các hạn chế.

**Việc bạn chuẩn bị trước khi bấm giờ:** Claude API key, token Cesium ion, chọn một đoạn cao tốc thật làm vị trí demo (tỉnh + kinh tuyến trục VN-2000), cài sẵn Python 3.12, uv, Node 20+, pnpm, ODA File Converter, và có bản PDF QCVN 117:2024 + TCVN 5729:2012.

## Prompt khởi động cho từng agent

**Xuất tài liệu này ra Markdown, lưu thành `docs/PLAN.md` trong repo trống, rồi dán lần lượt các prompt dưới đây.** Mọi prompt đều trỏ về file trong repo thay vì lặp lại nội dung, nên khi kế hoạch thay đổi chỉ cần sửa một chỗ.

### 1. `AGENTS.md` (Claude Code viết ở T00, đây là bản khởi đầu)

```markdown
# Duyệt Đường Drawing — luật chung cho mọi agent

## Mục tiêu
Demo 5 giờ: upload LandXML/DXF đoạn cao tốc → RoadModel → corridor 3D đặt trên bản đồ
→ kiểm tra luật QCVN 117:2024/BGTVT + TCVN 5729:2012 → hiển thị sai phạm 2D/3D + xuất Excel.
Chi tiết: docs/PLAN.md. Phạm vi "không làm" trong PLAN là bắt buộc.

## Luật cứng
- Kết luận đạt/không đạt chỉ do code so số. LLM chỉ đọc chữ trên bản vẽ và viết `explanation`.
- Không bao giờ tự bịa giá trị ngưỡng tiêu chuẩn. Ngưỡng chỉ lấy từ rules/*.yaml.
- Chỉ Claude Code sửa: backend/app/schema/, docs/contracts/, rules/, AGENTS.md.
- Mỗi task chỉ sửa các đường dẫn ghi trong file task của nó.
- Thư viện được dùng: xem docs/PLAN.md mục "Công nghệ chốt". Muốn thêm thì hỏi.
- Viết test trước. Task chỉ "xong" khi lệnh test trong file task chạy xanh.
- Đơn vị: mét, %, độ. Lý trình lưu bằng mét (float), hiển thị Km x+xxx.
- Tọa độ nội bộ = hệ EPSG của dự án; chỉ đổi sang WGS84 ở tầng geo/ và API.

## Lệnh
- Backend: cd backend && uv run pytest -q
- Frontend: cd frontend && pnpm test && pnpm dev
- E2E: cd e2e && pnpm playwright test

## Giao tiếp
- Task: docs/tasks/Txx-*.md, trạng thái todo → doing → review → done.
- Lỗi: docs/bugs/Bxx.md. Nghiên cứu: docs/research/. Tiến độ: docs/STATUS.md.
- Nhánh: feat/Txx. Chỉ Claude Code merge vào main.
```

### 2. Prompt cho Claude Code (trưởng dự án)

```text
Bạn là trưởng dự án kỹ thuật cho Duyệt Đường Drawing. Đọc docs/PLAN.md kỹ trước khi làm gì.
Codex là lập trình viên, Antigravity là nghiên cứu + kiểm thử; tôi là chủ dự án duyệt cổng.
Ngân sách thời gian: 5 giờ, tính từ bây giờ. Ghi giờ bắt đầu vào docs/STATUS.md.

Việc ngay bây giờ (T00, xong trong 30 phút, đây là Cổng 1):
1. Dựng cấu trúc repo đúng mục "Cấu trúc repo"; backend uv + FastAPI, frontend Vite React TS + Cesium (resium).
2. Viết AGENTS.md (bản khởi đầu trong PLAN), CLAUDE.md chỉ gồm "@AGENTS.md" + vai trò của bạn,
   và .agents/rules/project.md trỏ về AGENTS.md.
3. Viết Pydantic RoadModel và Violation đúng mục "Mô hình dữ liệu chung" và "Schema Violation";
   xuất JSON Schema vào docs/contracts/; viết OpenAPI stub cho các endpoint trong PLAN (trả dữ liệu giả).
4. Tạo rules/cao_toc_v1.yaml với đủ mã luật trong PLAN, mọi ngưỡng = null, verified_by = null.
5. Tạo docs/tasks/T01..T12 từ bảng "Đặc tả module": mỗi file có mục tiêu, đầu vào/đầu ra,
   đường dẫn được sửa, tiêu chí Xong khi, lệnh test, phụ thuộc. Phân luồng Codex A/B/C theo Lịch 5 giờ.
6. Commit, báo tôi kiểm Cổng 1, và đưa 3 câu lệnh tôi cần dán cho Codex A, B, C.

Sau Cổng 1: review + merge task ở trạng thái review, làm T08, cập nhật STATUS mỗi 30 phút,
biến docs/bugs thành task. Nếu trễ cổng, đề xuất cắt theo bảng cắt giảm, không tự kéo dài.
Không tự mở rộng phạm vi. Khi phân vân giữa hai cách, chọn cách đơn giản hơn và ghi lại lý do.
```

### 3. Prompt cho Codex (dùng lại cho mọi task, chỉ đổi mã task)

```text
Bạn là lập trình viên trong dự án Duyệt Đường Drawing. Đọc AGENTS.md, rồi đọc docs/tasks/T05-corridor.md.
Làm trên nhánh feat/T05 (tạo git worktree riêng nếu chưa có).
1. Đổi trạng thái task sang doing.
2. Viết test trước từ mục "Xong khi", chạy để thấy đỏ.
3. Code cho đến khi xanh. Chỉ sửa đường dẫn được phép trong file task.
4. Không sửa schema/contracts/rules. Nếu hợp đồng thiếu trường, ghi mục "Cần Claude Code" cuối file task rồi dừng.
5. Không tự đặt giá trị ngưỡng tiêu chuẩn.
6. Xong: chạy toàn bộ test backend, dán kết quả + tóm tắt thay đổi vào cuối file task, đổi sang review, commit.
Giới hạn: 60 phút. Quá 45 phút mà chưa xanh thì dừng và ghi rõ đang kẹt ở đâu.
```

### 4. Prompt cho Antigravity — nghiên cứu (bắt đầu cùng lúc với T00)

```text
Bạn phụ trách nghiên cứu cho dự án Duyệt Đường Drawing. Đọc AGENTS.md và docs/PLAN.md mục "Bộ luật kiểm tra v1".
Không sửa code ứng dụng.

Việc 1 (60 phút): với từng mã luật H-*, V-*, X-*, tra giá trị ngưỡng cho các cấp tốc độ 120/100/80 km/h
trong QCVN 117:2024/BGTVT (ưu tiên, bắt buộc) và TCVN 5729:2012. File PDF gốc ở docs/standards/.
Ghi vào docs/research/thresholds.md dạng bảng: mã luật | tốc độ | giá trị | đơn vị | văn bản | mục | bảng | trang
| trích nguyên văn ngắn. Giá trị nào không tìm thấy trong bản gốc thì ghi "KHÔNG TÌM THẤY", tuyệt đối không đoán.
Nếu hai văn bản khác nhau, ghi cả hai và đánh dấu mâu thuẫn.

Việc 2: chuẩn bị dữ liệu nền cho vùng demo (tọa độ trong docs/STATUS.md): tải ô DEM Copernicus GLO-30
trùm vùng đó vào data/dem/, xuất sông ngòi, đường hiện hữu, khu dân cư từ OpenStreetMap ra data/osm/*.geojson.
Ghi nguồn và ngày tải.
```

### 5. Prompt cho Antigravity — kiểm thử (từ giờ thứ 2)

```text
Bạn phụ trách kiểm thử. Đọc AGENTS.md và docs/PLAN.md mục "Kịch bản demo".
1. Kiểm samples/: tuyến mẫu có hợp lý về kỹ thuật không; mỗi lỗi trong expected_violations.json
   có thực sự tồn tại trong file mẫu không. Ghi nhận xét vào docs/research/sample-review.md.
2. Viết test Playwright trong e2e/ cho 7 bước của kịch bản demo.
3. Mỗi khi main có commit mới: chạy backend + frontend, dùng browser agent đi qua kịch bản demo,
   chụp màn hình từng bước. Kiểm riêng: tuyến có nằm đúng vị trí trên ảnh vệ tinh không,
   mô hình 3D có bị chìm dưới địa hình hoặc lơ lửng không, bấm sai phạm camera có bay đúng chỗ không.
4. Mỗi lỗi một file docs/bugs/Bxx.md: mức độ, bước tái hiện, kỳ vọng, thực tế, ảnh.
Không sửa code ứng dụng.
```

## Kiểm thử, rủi ro và giai đoạn 2

**Cách kiểm thử cốt lõi là "đáp án gài sẵn"**: tuyến mẫu do chính nhóm sinh ra, nên biết trước lỗi nằm ở lý trình nào và giá trị bao nhiêu. Hệ thống đúng là bắt đủ lỗi đó và không báo gì trên một tuyến "sạch".

### Ba tầng kiểm thử

| Tầng | Kiểm gì | Ai | Khi nào |
| --- | --- | --- | --- |
| Đơn vị (pytest, Vitest) | Hình học so với nghiệm giải tích; parser đọc đúng file mẫu; mỗi luật với ca đạt / không đạt / sát ngưỡng | Codex | Trong mỗi task |
| Tích hợp (pytest + API) | File mẫu → `/process` → sai phạm khớp `expected_violations.json`: 100% bắt được, 0 báo sai trên tuyến sạch | Claude Code | Mỗi lần merge |
| E2E (Playwright + browser agent) | 7 bước kịch bản demo; vị trí trên bản đồ; 3D không chìm / lơ lửng; camera bay đúng | Antigravity | Mỗi lần `main` đổi |

**Kiểm tra thủ công của bạn (15 phút trước Cổng 4):** dò từng ngưỡng trong `rules/cao_toc_v1.yaml` với bản gốc QCVN 117 và điền `verified_by`. Đây là phần duy nhất không giao cho AI.

### Rủi ro và cách cắt giảm

| Rủi ro | Dấu hiệu | Cắt / xử lý |
| --- | --- | --- |
| Clothoid tốn thời gian | T04 quá 45 phút | Xấp xỉ clothoid bằng chuỗi Fresnel/lấy mẫu dày; nếu vẫn kẹt, tuyến mẫu chỉ dùng thẳng + cung tròn và báo rõ hạn chế |
| Mô hình 3D chìm hoặc lơ lửng trên bản đồ | Antigravity báo lỗi E2E | Cao độ thiết kế (hệ cao độ quốc gia) khác cao độ ellipsoid của Cesium: thêm bù geoid; tạm thời kẹp mô hình theo địa hình |
| Sai múi chiếu VN-2000 | Tuyến hiện ngoài biển / sang tỉnh khác | Luật G-CRS cảnh báo; giao diện chọn theo tỉnh |
| Không có token Cesium hoặc mất mạng | Bản đồ trắng | Dự phòng OpenStreetMap + ellipsoid; video demo quay sẵn |
| Ngưỡng chưa xác minh kịp | Cổng 4 mà `verified_by` còn trống | Demo với nhãn "ngưỡng chưa xác minh" hiển rõ, không giấu |
| Xung đột merge do chạy song song | Nhiều nhánh sửa cùng file | Luật "mỗi task một thư mục"; hợp đồng đóng băng sau Cổng 1 |
| Agent tự nới phạm vi | Thấy code đọc scan, đăng nhập… | Claude Code từ chối merge; phạm vi "không làm" nằm trong `AGENTS.md` |

**Thứ tự cắt khi trễ (cắt từ trên xuống):** T12 IFC → T11 PDF → G-CROSS (OSM) → taluy + DEM trong 3D → T03 DXF → xuất Excel (đổi thành tải JSON). **Không bao giờ cắt:** LandXML → kiểm tra → hiển thị sai phạm trên bản đồ, vì đó là xương sống của demo.

### Giai đoạn 2 (sau 5 giờ)

1. **Cầu và cầu vượt:** dùng lại toàn bộ hạ tầng tuyến. Thêm: đọc vị trí mố trụ theo lý trình, khổ thông thuyền/tĩnh không dưới cầu vượt (so cao độ đáy dầm với mặt đường bên dưới), chiều dài cầu so với bề rộng sông từ OSM, mô hình IFC 4.3 của cầu. Mối nối: G-CROSS ở v1 chính là chỗ phát hiện "cần cầu mà hồ sơ không có".
2. Tầm nhìn dừng xe, phối hợp bình đồ – trắc dọc, nút giao.
3. Đọc bản vẽ scan bằng mô hình thị giác (bảng yếu tố cong, khung tên, số liệu trắc dọc), luôn kèm bước người xác nhận.
4. Nối với phần RAG văn bản của Duyệt Đường (kế hoạch trước): mỗi sai phạm bấm vào được để mở đúng điều khoản gốc.

## Nguồn

- [QCVN 117:2024/BGTVT – Quy chuẩn kỹ thuật quốc gia về đường bộ cao tốc](https://thuvienphapluat.vn/TCVN/Giao-thong/QCVN-117-2024-BGTVT-Duong-bo-cao-toc-921300.aspx)
- [Thông tư 57/2024/TT-BGTVT (thay thế Thông tư 06/2024 và QCVN 115:2024)](https://thuvienphapluat.vn/van-ban/Giao-thong-Van-tai/Thong-tu-57-2024-TT-BGTVT-Quy-chuan-ky-thuat-quoc-gia-duong-bo-cao-toc-635197.aspx)
- [TCVN 5729:2012 Đường ô tô cao tốc – Yêu cầu thiết kế](https://thuvienphapluat.vn/TCVN/Giao-thong/TCVN-5729-2012-Duong-o-to-cao-toc-Yeu-cau-va-thiet-ke-905886.aspx?tab=2)
- [EPSG:9207 VN-2000 / TM-3 104-30](https://epsg.io/9207-5194) · [EPSG:3405 VN-2000 / UTM 48N](https://epsg.io/3405)
- [IFC alignment – OSArch wiki](https://wiki.osarch.org/ifc-industry-foundation-classes-ifc-alignment/)
- [landxml\_parser (tham khảo cấu trúc đọc LandXML)](https://github.xiaohuzi123231346.workers.dev/mac999/landxml_parser)
- [Antigravity – rules, workflows, skills](https://rkalani1.github.io/agent-builder-field-guide/platforms/antigravity/) · [Antigravity – Browser use](https://antigravity.google/docs/browser?pubdate=20251119)
