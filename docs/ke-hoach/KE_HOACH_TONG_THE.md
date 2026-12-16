# Kế hoạch tổng thể: Đội AI thiết kế, thẩm tra và thanh tra công trình giao thông

Lập ngày 16/12/2026 từ repo `Haitriu/-tcvn-copilot`, commit `85b4e02`. Đi kèm: [Phân công cho Dot và Duet](PHAN_CONG_DOT_DUET.md).

---

## 0. Tóm tắt

**Đích sản phẩm.** Kỹ sư tải lên hồ sơ thiết kế ở bất kỳ dạng tệp nào. Hệ thống dựng lại công trình thành mô hình 3D như thật và đặt vào bản đồ 3D địa lý thật. Sau đó hệ thống tự kiểm ba việc: (1) thiết kế có đúng kỹ thuật không, (2) có vi phạm quy chuẩn hay văn bản pháp luật nào không, (3) đề xuất phương án tối ưu hơn, kể cả cho luồng giao thông. Ví dụ dùng xuyên suốt tài liệu: cầu vượt tại nút Láng – Nguyễn Trãi (Ngã Tư Sở, Hà Nội).

**Bạn đang có gì.** Nền móng tốt cho phần "kiểm tra có căn cứ", nhưng mới ở mức demo cho đường cao tốc:

- TCVN-Copilot: kho văn bản có tách Điều/Khoản, đồ thị hiệu lực văn bản, tra cứu lai BM25 + vector, hỏi đáp có kiểm trích dẫn, rà soát hồ sơ thuyết minh, xuất Word/Excel, phân quyền, hàng đợi job.
- Duyệt Đường Drawing: đọc LandXML (đủ bình đồ, trắc dọc, mặt cắt) và DXF (chỉ bình đồ). Dựng thân đường 3D (`corridor.glb`), chạy 14 luật hình học và địa lý, hiển thị trên Cesium, xuất phiếu Excel. Có thêm chế độ tự vẽ tuyến trên bản đồ và dò nét từ ảnh.
- Kiến trúc đúng hướng và nên giữ: máy so số, LLM không quyết định ngưỡng, trích dẫn bị code kiểm, mọi dịch vụ ngoài có bản Fake để test.

**Khoảng cách tới đích rất lớn. Phần thiếu lớn nhất không nằm ở code:**

1. **Cả 14/14 luật có `verified_by: null`.** Ngưỡng lấy từ trang thứ cấp, chưa dò bản gốc, còn 6 nhóm mâu thuẫn giữa QCVN 117:2024, TCVN 5729:2012 và TCVN 4054:2005.
2. **Chưa có hồ sơ bản vẽ thật nào.** Mọi kiểm thử chạy trên tuyến mẫu tự sinh có 8 lỗi gài sẵn.
3. **Chưa có mô hình cầu, nút giao, đường đô thị.** Hệ thống hiện chỉ hiểu tuyến đường cao tốc. Ví dụ cầu vượt Láng – Nguyễn Trãi hiện **không làm được**.
4. **Chưa có dữ liệu hiện trạng Hà Nội.** DEM và OSM mẫu chỉ phủ một ô ở Hà Nam. Code đang ghi cứng khung này.
5. **Chưa có phần tối ưu và mô phỏng giao thông.**

**Cần nói thẳng về mục tiêu "thay thế hoàn toàn".** Theo pháp luật xây dựng hiện hành, hồ sơ thiết kế và thẩm tra phải do tổ chức đủ điều kiện năng lực và cá nhân có chứng chỉ hành nghề ký, chịu trách nhiệm. AI không có tư cách pháp lý để ký. Mục tiêu thực tế và vẫn rất có giá trị là: **đội AI làm phần lớn khối lượng, kỹ sư có chứng chỉ chỉ rà và ký.** Mục 3 đặt thang đo cụ thể cho mức tự động này.

**Lộ trình.** 6 giai đoạn, khoảng 12 tháng tới bản thử nghiệm với đơn vị tư vấn thật. Hai agent Dot và Duet chạy 24/7 nên tốc độ viết code không phải nút thắt. Nút thắt là dữ liệu thật, chuyên gia dò ngưỡng và các quyết định chỉ bạn làm được. Chi tiết ở mục 6, chia việc ở [file riêng](PHAN_CONG_DOT_DUET.md).

---

## 1. Hiện trạng thực tế của repo

### 1.1 Kiểm chứng đã chạy

| Hạng mục | Kết quả | Ghi chú |
|---|---|---|
| Clone repo, `uv sync --frozen` | Đạt | Python 3.13.18, Linux |
| `pytest -q` toàn bộ backend | **320 passed**, 117 warnings, 61 giây | Không cần mạng, LLM và embedder dùng bản Fake |
| `npm run build`, E2E Playwright, Docker | Chưa chạy trong lần đánh giá này | README ghi Docker **chưa từng chạy thử** |

### 1.2 Bảng đánh giá theo năng lực

Mức: ✅ dùng được · 🟡 demo/một phần · ❌ chưa có.

| Năng lực cần cho đích | Hiện có trong repo | Mức | Thiếu |
|---|---|---|---|
| **Đọc LandXML** | `parsers/landxml.py`: đoạn thẳng, cung tròn, clothoid, trắc dọc, mặt cắt; chống XXE | ✅ | Siêu cao đầy đủ, nhiều tuyến, nhánh nút giao |
| **Đọc DXF/DWG** | `parsers/dxf.py`: chỉ bình đồ ở layer `TIM_TUYEN`, clothoid nhận gần đúng | 🟡 | Trắc dọc, mặt cắt, ánh xạ layer tự do, DWG |
| **Đọc PDF bản vẽ** | T11 ở trạng thái `todo`; `ingest` chỉ đọc PDF văn bản | ❌ | PDF vector, PDF scan, khung tên, bảng yếu tố cong |
| **Đọc IFC/BIM** | T12 ở trạng thái `todo` | ❌ | IFC 4.3 IfcAlignment, IfcBridge, IfcRoad |
| **Ảnh, phác thảo** | `sketch.py`, `ImageTrace.tsx`: vẽ tim tuyến trên bản đồ hoặc dò nét ảnh theo 2 mốc | 🟡 | Hiệu chỉnh phối cảnh, đọc chữ, kết cấu |
| **Mô hình dữ liệu chung** | `RoadModel` (Pydantic): tuyến + mặt cắt điển hình | 🟡 | Cầu, trụ, mố, nhánh, nút, công trình hiện hữu, nguồn gốc từng trường |
| **Dựng 3D** | `corridor/`: quét mặt cắt dọc tuyến, mái taluy gặp DEM, xuất GLB | 🟡 | Kết cấu cầu, tường chắn, cầu dẫn, vật liệu, LOD |
| **Đặt lên bản đồ thật** | VN-2000 → WGS84 qua pyproj, Cesium + OSM, Cesium ion tùy chọn | 🟡 | Nhà cửa 3D, metro, sông, ranh giới, dữ liệu Hà Nội |
| **Chọn vị trí đặt công trình** | Chọn 8 khung nhìn có sẵn, khoanh vùng, vẽ tim tuyến | 🟡 | Đặt công trình theo 2 điểm neo, khớp vào tim đường hiện hữu |
| **Kiểm tra hình học** | `checks/`: H-RMIN, H-SPIRAL, H-TANGENT, H-SE, V-GMAX, V-GLEN, V-RCREST, V-RSAG, X-LANE, X-COUNT, X-SHOULDER, X-MEDIAN | 🟡 | Chỉ có luật cao tốc. Thiếu tầm nhìn, tĩnh không, dốc cầu dẫn, nút giao, đường đô thị |
| **Kiểm tra địa lý** | G-CRS (khung bao thô), G-CUTFILL (DEM 30 m), G-ROW (ranh giới tải lên), G-CROSS (OSM mẫu) | 🟡 | Va chạm 3D với công trình hiện hữu, quy hoạch, chỉ giới đường đỏ |
| **Ngưỡng đã duyệt** | `rules/cao_toc_v1.yaml`, có cơ chế `verified_by` | ❌ | 14/14 luật chưa duyệt, 6 mâu thuẫn chưa giải |
| **Kiểm tra pháp lý** | `validity` (đồ thị hiệu lực), `qa` (hỏi đáp có trích dẫn), `review` (rà thuyết minh). Danh mục 21 văn bản ở `catalog.json` | 🟡 | Chưa nối vào kết quả bản vẽ. Chưa kiểm thủ tục, quy hoạch, đất đai, môi trường |
| **Kiểm tra kết cấu** | Không có | ❌ | Tải trọng, tổ hợp, FEM, kiểm tra tiết diện |
| **Đề xuất phương án tối ưu** | Không có | ❌ | Bộ sinh phương án, hàm mục tiêu, so sánh |
| **Mô phỏng luồng giao thông** | Không có | ❌ | Mạng lưới, lưu lượng, mô phỏng trước/sau |
| **Báo cáo** | Excel phiếu kiểm tra, Word/Excel rà soát, DXF xuất phác thảo | 🟡 | Báo cáo thẩm tra hợp nhất, truy ngược nguồn |
| **Quản lý dự án và phiên bản** | Thư mục theo lần tải + `project.json` | 🟡 | Chỉ mục DB, lịch sử chạy, so sánh phiên bản (ROADMAP M3) |
| **Vận hành** | FastAPI, worker, Docker Compose, nginx | 🟡 | CI, Docker chạy thật, sao lưu, giám sát |

### 1.3 Điểm yếu cụ thể trong mã cần sửa sớm

| Vị trí | Vấn đề | Hệ quả |
|---|---|---|
| `backend/app/drawing/pipeline.py:153` và `:195` | `allow_unverified=True` ghi cứng | Không có chế độ "chỉ dùng luật đã duyệt". Việc này đã nằm trong ROADMAP M2 |
| `backend/app/drawing/pipeline.py:168` | Khung phủ OSM ghi cứng 105.86–105.99 E, 20.55–20.66 N (Hà Nam) | Ngã Tư Sở nằm quanh 105.82 E, 21.00 N, ngoài khung, nên G-CROSS không chạy ở Hà Nội |
| `backend/app/drawing/geo/__init__.py:70` | `in_vietnam` chỉ là khung bao chữ nhật | Không phát hiện sai múi chiếu trong nội địa |
| `frontend/src/drawing/DrawingPage.tsx:12` | Bảng tỉnh → EPSG ghi cứng 8 tỉnh | Thiếu phần lớn tỉnh, không có kinh tuyến trục riêng từng tỉnh |
| `.gitignore` (`data/*`) | `data/drawing/` không lên GitHub | Lô `demo-20261215`, `sources-20261216` mà `catalog.json` trỏ tới **không có trong repo**. Ai clone về sẽ thiếu dữ liệu |
| `AGENTS.md` | Cấm agent commit, cấm gọi mạng | Mâu thuẫn với cách vận hành Dot và Duet 24/7. Cần viết lại (xem file phân công) |
| `docs/drawing/tasks/*.md` | Lệnh test trỏ tới `/home/trieupdh/...` | Agent trên máy khác chạy sai đường dẫn |
| Repo không có `.github/workflows` | Không có CI | Hai agent cùng đẩy code mà không có cổng tự động thì `main` sẽ vỡ |

### 1.4 Những gì nên giữ nguyên

- Sáu nguyên tắc trong README (LLM không quyết định hiệu lực và ngưỡng, trích dẫn phải có nguyên văn, có bản Fake, chỉ mục chỉ gồm văn bản công khai, hồ sơ mật không gửi ra ngoài, việc lâu chạy bằng job).
- Hợp đồng `RoadModel` và `Violation`: mở rộng, không đập đi.
- Cách dựng 3D theo tham số (bình đồ + trắc dọc + mặt cắt → quét thân đường). Đây là cách Civil 3D và OpenRoads làm, chính xác hơn để AI "đoán hình".
- Quy trình kho dữ liệu hai lớp `raw/` bất biến và `normalized/` có manifest, mã băm.

---

## 2. Thế giới đã có gì

### 2.1 Theo từng năng lực

| Năng lực | Đã có trên thế giới | Độ chín | Bài học cho dự án |
|---|---|---|---|
| Đặt công trình ý tưởng vào bối cảnh thật | [Autodesk InfraWorks](https://www.autodesk.com/ae/products/infraworks) dựng phương án hạ tầng trong bối cảnh hiện trạng. [OpenRoads Designer 2026](https://www.bentley.com/en/blog/openroads-designer-2026-and-the-roads-behind-the-summer-of-football/) nhập địa hình Cesium World Terrain. [Cesium 2026](https://cesium.com/blog/2026/06/30/unlock-design-intelligence/) mở rộng hỗ trợ BIM/CAD trong Cesium ion, có ví dụ cầu vượt UDOT từ tệp OpenRoads | Thương mại, chín | Không cạnh tranh về dựng hình. Khác biệt nằm ở **kiểm tra theo chuẩn Việt Nam + pháp lý + tối ưu** |
| Bản đồ 3D như thật | [Google Photorealistic 3D Tiles](https://developers.google.com/maps/documentation/tile/3d-tiles?hl=vi) theo chuẩn OGC 3D Tiles, hiển thị được trong CesiumJS và qua [Cesium ion](https://cesium.com/blog/2023/10/26/photorealistic-3d-tiles-in-cesium-ion/) | Chín | **Chưa xác nhận độ phủ Hà Nội.** Phải kiểm tra danh sách vùng phủ trước khi phụ thuộc. Dự phòng: OSM Buildings |
| Bản vẽ 2D → 3D | Purdue: [PDF cầu → 3D bán tự động](https://polytechnic.purdue.edu/newsroom/purdue-polytechnic-researchers-automate-3d-bridge-modeling-reduce-engineering-time), trung bình 10 phút 43 giây so với khoảng 5 giờ làm tay. [Fraunhofer Plan2Model](https://www.ipm.fraunhofer.de/en/bu/object-shape-detection/applications/construction-smart-city/plan2model.html). [PDF2BIM dựa trên IFC](https://impact.ornl.gov/en/publications/semiautomatic-ifc-based-bim-reconstruction-for-as-designed-bridge-2/) | Nghiên cứu, **bán tự động** | Chưa có sản phẩm tự động hoàn toàn cho cầu đường. Thiết kế theo hướng "AI đề xuất từng trường, người xác nhận" |
| AI đọc bản vẽ kỹ thuật | [MechVQA 2026](https://arxiv.org/pdf/2605.30794): 3,3 nghìn bản vẽ, 21 nghìn cặp hỏi đáp. [Khung lai nhiều bước](https://arxiv.org/pdf/2510.21862): đọc khung tên F1 0,533, tỷ lệ ảo giác 0,478 | Nghiên cứu, còn ảo giác cao | Số đọc bằng mô hình thị giác **không được dùng thẳng để kết luận**. Phải có vùng nguồn trên trang và người xác nhận hoặc đối chiếu chéo |
| Kiểm tra tuân thủ tự động bằng LLM | [LLM + Revit sinh script kiểm tra](https://arxiv.org/abs/2506.20551v1), BuildThemis, GraphCompliance. [Vòng kín nhiều agent, solver làm trọng tài](https://arxiv.org/pdf/2608.07978). Code2Check: LLM trích yêu cầu, luật chạy xác định, kiến trúc sư duyệt | Nghiên cứu 2025–2026 | Khớp đúng nguyên tắc repo. Giữ "máy quyết định, LLM diễn giải". Có thể dùng LLM để **soạn nháp luật YAML** cho người duyệt |
| Chuẩn mở BIM hạ tầng | [IFC 4.3 IfcAlignment](https://ifc43-docs.standards.buildingsmart.org/IFC/RELEASE/IFC4x3/HTML/lexical/IfcAlignment.htm), IfcRoad, IfcBridge. Kiểm tra: [buildingSMART validate](https://github.com/buildingSMART/validate), [IDS Audit tool](https://github.com/buildingSMART/IDS-Audit-tool), [bộ kiểm tra alignment IFC 4.3](https://github.com/bSI-RailwayRoom/IFC-Rail-Unit-Test-Reference-Code). [Xbim.IDS.Validator](https://www.github.com/xBimTeam/Xbim.IDS.Validator) cấm dùng thương mại nếu không mua giấy phép | Chuẩn chín, công cụ cho cầu đường còn thiếu | Dùng IFC 4.3 làm định dạng trao đổi vào/ra. Lưu ý giấy phép từng thư viện |
| Thiết kế kết cấu bằng agent | [Agent sinh mã OpenSeesPy và tự chạy](https://www.taylorfrancis.com/chapters/oa-edit/10.1201/9781003778677-310/agentic-structural-analysis-bridges-using-large-language-models-jiachen-liu-ziheng-geng-zhipeng-li-minghui-cheng). [BrDSL](https://trid.trb.org/View/2685234): sinh đặc tả cầu dầm thép giản đơn và kiểm FEM. [Thiết kế lan can bê tông theo AASHTO LRFD nhiều agent](https://arxiv.org/pdf/2606.12040) | Nghiên cứu, phạm vi hẹp | Kết cấu làm sau cùng, phạm vi hẹp (dầm giản đơn), luôn gắn nhãn "sơ bộ". TCVN 11823:2017 có 12 phần, cần bản gốc |
| Mô phỏng giao thông | [SUMO](https://www.eclipse.org/community/eclipse_newsletter/2017/august/article2.php) mã nguồn mở, nhập OSM. OSM [không mô tả nút giao rõ ràng](https://nsm.inf.tu-dresden.de/bib/meng2022topologypreserving/meng2022topologypreserving.pdf) nên mạng nhập tự động thiếu chính xác. [CrossFlow](https://arxiv.org/abs/2508.10733) hiệu chỉnh bằng số liệu đếm xe rẽ | Chín (SUMO), cần hiệu chỉnh | Dùng SUMO. Mạng nút phải dựng tay hoặc chỉnh từ mô hình thiết kế. Bắt buộc có số liệu đếm xe để kết luận |
| Tối ưu tuyến | GA tối ưu đồng thời bình đồ và trắc dọc ([Nottingham](https://www.academia.edu/121074489/A_Genetic_Algorithm_Approach_to_a_3D_Highway_Alignment_Development)), tối ưu đa mục tiêu khối lượng đào đắp ([arXiv 1602.01379](https://ar5iv.arxiv.org/html/1602.01379)), tổng quan Kang–Jha–Schonfeld 2012 | Học thuật, ít mã nguồn mở | Tự viết với phạm vi hẹp, dùng thư viện tối ưu đa mục tiêu sẵn có |

### 2.2 Văn bản Việt Nam liên quan trực tiếp

Danh sách này cần Duet xác minh hiệu lực trước khi dùng. Hai văn bản đầu đã thay đổi trong năm 2026.

| Văn bản | Vai trò | Ghi chú |
|---|---|---|
| Luật Xây dựng 135/2025/QH15 | Khung pháp lý thiết kế, thẩm định | [Hiệu lực từ 01/7/2026](https://thuvienphapluat.vn/phap-luat-nha-dat/luat-xay-dung-2025-luat-so-1352025qh15-co-hieu-luc-tu-khi-nao-13359.html), thay Luật Xây dựng 2014. Có quy định chuyển tiếp cho thiết kế đã duyệt trước ngày này |
| Nghị định 217/2026/NĐ-CP | Quản lý hoạt động xây dựng | Theo tìm kiếm, có hiệu lực 01/7/2026. **Cần đọc bản gốc** cho phần thẩm định thiết kế |
| Luật Đường bộ 35/2024/QH15 | Kết cấu hạ tầng đường bộ | Đã có trong `catalog.json` |
| QCVN 117:2024/BGTVT | Đường cao tốc (bắt buộc) | Thay QCVN 115:2024. Bộ luật hiện tại dựa vào đây |
| TCVN 13592:2022 | Đường đô thị, yêu cầu thiết kế | Thay TCXDVN 104:2007. **Bắt buộc cho ví dụ Láng – Nguyễn Trãi.** [Bản PDF trên trang Sở GTVT TP.HCM](https://sgtvt.hochiminhcity.gov.vn/Files/1032/01-TCVN%2013592_2022_%C4%90%C6%B0%E1%BB%9Dng%20%C4%91%C3%B4%20th%E1%BB%8B_Y%C3%AAu%20c%E1%BA%A7u%20thi%E1%BA%BFt%20k%E1%BA%BF%20(1).pdf) |
| TCVN 11823:2017 (12 phần) | Thiết kế cầu đường bộ | Phần 2 về bố trí chung và đặc điểm vị trí, nơi dự kiến có tĩnh không. Chưa tìm được trị số tĩnh không đã xác minh |
| TCVN 5729:2012, TCVN 4054:2005 | Cao tốc, đường ô tô | Nguồn của 6 mâu thuẫn hiện có |
| QCVN 41:2024/BGTVT | Báo hiệu đường bộ | Dùng cho tổ chức giao thông, không phải tĩnh không cầu |
| QCVN 07:2023/BXD | Hệ thống công trình hạ tầng kỹ thuật | Liên quan công trình ngầm, hào kỹ thuật |
| TCVN 14478:2025 | Kiểm định cầu đường bộ | Liên quan giai đoạn khai thác |

**Nguyên tắc pháp lý giúp giải 6 mâu thuẫn.** QCVN là bắt buộc. TCVN là tự nguyện, trở thành bắt buộc khi được đưa vào danh mục tiêu chuẩn áp dụng của dự án. Vì vậy hệ thống **không nên chọn một ngưỡng chung** khi QCVN và TCVN khác nhau. Mỗi dự án khai báo hồ sơ tiêu chuẩn áp dụng. Luật chạy lấy QCVN làm sàn, rồi thêm TCVN mà dự án đã chọn. Chuyên gia vẫn phải xác nhận cách hiểu này với văn bản gốc.

---

## 3. Định vị lại mục tiêu cho đo được

### 3.1 Thang mức tự động cho từng vai

| Mức | Ý nghĩa | Người làm gì |
|---|---|---|
| L0 | Không có hỗ trợ | Làm toàn bộ |
| L1 | AI gợi ý, tra cứu | Làm chính, tham khảo AI |
| L2 | AI làm, người kiểm **từng mục** | Duyệt mọi phát hiện, mọi trường đọc được |
| L3 | AI làm, người kiểm **mẫu** và mục rủi ro cao | Duyệt mục có nhãn cần xem xét và một tỷ lệ mẫu ngẫu nhiên |
| L4 | AI làm, người **chỉ ký** | Đọc báo cáo tổng, ký |

| Vai trò cần thay | Hôm nay | Mục tiêu tháng 6 | Mục tiêu tháng 12 |
|---|---|---|---|
| Đọc hồ sơ, dựng mô hình | L1 (LandXML tốt, còn lại thủ công) | L2 cho LandXML, IFC, DXF, PDF vector | L3 cho LandXML, IFC. L2 cho PDF scan |
| Thẩm tra hình học tuyến, mặt cắt | L1 (ngưỡng chưa duyệt) | L3 cho cao tốc và đường đô thị | L3 + tĩnh không, tầm nhìn |
| Thanh tra pháp lý, quy chuẩn | L1 (hỏi đáp có trích dẫn) | L2 cho hiệu lực văn bản viện dẫn và thành phần hồ sơ | L3 cho các mục đã có luật |
| Thiết kế, đề xuất phương án | L0 | L1 (phương án sơ bộ cầu vượt) | L2 (phương án có so sánh, người chọn) |
| Kết cấu cầu | L0 | L0 | L1 (kiểm sơ bộ dầm giản đơn) |
| Đánh giá luồng giao thông | L0 | L1 | L2 khi có số liệu đếm xe |

L4 cho thẩm tra là đích dài hạn, chỉ nghĩ tới sau khi đo được độ đúng trên hồ sơ thật (mục 8).

### 3.2 Nguyên tắc bổ sung (thêm vào sáu nguyên tắc hiện có)

7. **Solver hoặc bộ luật quyết định đạt, không đạt.** LLM chỉ đọc, đề xuất phương án và diễn giải.
8. **Mỗi con số trong mô hình có nguồn gốc.** Ghi tệp, trang hoặc lớp, vùng tọa độ, cách trích, độ tin cậy, người xác nhận.
9. **Mỗi kiểm tra trả một trong năm trạng thái:** Đạt · Không đạt · Không áp dụng · Thiếu dữ liệu · Lỗi xử lý. Không bao giờ hiện "đạt toàn tuyến" khi còn mục thiếu dữ liệu.
10. **Tiêu chuẩn áp dụng theo hồ sơ dự án**, như mục 2.2.
11. **Bản vẽ tối ưu là phương án đề xuất**, có bảng so sánh với phương án gốc. Không ghi đè thiết kế gốc.
12. **Hiện trạng có ngày dữ liệu.** Kết luận về va chạm, quy hoạch, ranh giới ghi rõ dữ liệu ngày nào, nguồn nào.

---

## 4. Kiến trúc mục tiêu

### 4.1 Đội AI gồm 8 vai

```
                         ┌──────────────────────────────────────────────┐
  Tệp mọi dạng ────────▶ │ 1. ĐỌC HỒ SƠ (Intake)                        │
  LandXML IFC DXF DWG    │   parser xác định + mô hình thị giác + người │
  PDF ảnh Excel Word     │   xác nhận → InfraModel có nguồn gốc         │
                         └──────────────┬───────────────────────────────┘
  Chọn vị trí trên bản đồ               │
          │              ┌──────────────▼───────────────┐   ┌─────────────────────────┐
          └────────────▶ │ 2. HIỆN TRẠNG (Site)         │   │ 3. DỰNG HÌNH (Modeler)  │
                         │ DEM, nhà 3D, đường, metro,   │──▶│ tuyến, cầu, trụ, mố,    │
                         │ sông, quy hoạch, ranh giới   │   │ cầu dẫn, tường chắn,    │
                         └──────────────┬───────────────┘   │ đặt vào bản đồ, GLB/IFC │
                                        │                   └───────────┬─────────────┘
              ┌─────────────────────────┼───────────────────────────────┤
              ▼                         ▼                               ▼
  ┌───────────────────────┐ ┌─────────────────────────┐ ┌───────────────────────────┐
  │ 4. KIỂM ĐỊNH KỸ THUẬT │ │ 5. THANH TRA PHÁP LÝ    │ │ 6. GIAO THÔNG             │
  │ hình học, tĩnh không, │ │ hiệu lực văn bản, thủ   │ │ SUMO trước/sau, độ trễ,   │
  │ va chạm 3D, tầm nhìn, │ │ tục, quy hoạch, chỉ     │ │ hàng chờ, thời gian đi    │
  │ kết cấu sơ bộ         │ │ giới, trích dẫn có kiểm │ │                           │
  └──────────┬────────────┘ └───────────┬─────────────┘ └─────────────┬─────────────┘
             └──────────────────────────┼─────────────────────────────┘
                                        ▼
                         ┌──────────────────────────────┐
                         │ 7. TỐI ƯU (Optimizer)        │  sinh phương án → chạy 4, 5, 6
                         │ Pareto: chi phí, vi phạm,    │  → giữ phương án không vi phạm
                         │ giao thông, giải phóng MB    │
                         └──────────────┬───────────────┘
                                        ▼
                         ┌──────────────────────────────┐
                         │ 8. ĐIỀU PHỐI + BÁO CÁO       │  job, phiên bản, báo cáo thẩm tra,
                         │ người có chứng chỉ duyệt, ký │  bản vẽ đề xuất DXF/IFC/LandXML
                         └──────────────────────────────┘
```

Mỗi vai là một module backend có hợp đồng vào ra, có bản Fake, chạy dưới dạng job. Gọi là "agent" về mặt sản phẩm, nhưng phần quyết định bên trong là code xác định.

### 4.2 Mô hình dữ liệu chung `InfraModel` v2

Mở rộng `RoadModel`, giữ tương thích ngược: một `RoadModel` cũ là `InfraModel` có đúng một tuyến và không có kết cấu. Ngữ nghĩa bám IFC 4.3 để xuất nhập dễ.

```jsonc
{
  "schema_version": "2.0",
  "project": { "name": "...", "crs": "EPSG:<mã VN-2000 theo kinh tuyến trục tỉnh>",
               "vertical_datum": "<hệ cao độ ghi trong hồ sơ, ví dụ Hòn Dấu>",
               "standard_profile": "do_thi_cau_vuot_v1" },   // hồ sơ tiêu chuẩn áp dụng
  "site": { "anchor_wgs84": [105.82, 21.003], "data_snapshot": "site-20261216-hn01" },
  "alignments": [                                 // nhiều tuyến: tuyến chính, nhánh, đường dưới cầu
    { "id": "A1", "role": "cau_vuot", "horizontal": [...], "vertical": [...],
      "superelevation": [...], "road_class": "do_thi_chinh", "design_speed_kmh": 60 }
  ],
  "cross_sections": [ { "alignment": "A1", "sta_from": 0, "sta_to": 420, "elements": [...] } ],
  "structures": [
    { "id": "B1", "type": "bridge", "alignment": "A1", "sta_from": 120, "sta_to": 380,
      "spans": [ { "length": 33, "girder": "I_BTCT_DUL", "deck_depth": 1.85 } ],
      "piers":     [ { "sta": 153, "type": "tru_than_dac", "footprint": [2.0, 8.0] } ],
      "abutments": [ { "sta": 120, "type": "mo_chu_U" } ],
      "approaches":[ { "sta_from": 0, "sta_to": 120, "type": "tuong_chan_co_cot" } ] }
  ],
  "existing": [ { "ref": "site:metro2A-viaduct", "kind": "viaduct", "source": "OSM ...", "as_of": "2026-12-01" } ],
  "constraints": [
    { "kind": "clearance_envelope", "under": "A2", "height_m": null, "source_rule": "BR-CLEAR-01" },
    { "kind": "red_line", "geometry": "...", "source": "user_upload", "as_of": "..." }
  ],
  "provenance": {
    "alignments.A1.horizontal[2].radius": {
      "file": "ban_ve_mat_bang.pdf", "page": 3, "bbox": [412, 233, 470, 249],
      "method": "pdf_vector_text", "raw": "R=250", "confidence": 0.97, "confirmed_by": "kysu_a" }
  }
}
```

Các giá trị số trong ví dụ chỉ minh họa cấu trúc, không phải trị số tiêu chuẩn. Trường `height_m: null` thể hiện đúng nguyên tắc: tĩnh không lấy từ luật đã duyệt, không ghi trong mô hình.

### 4.3 Bộ luật v2

Giữ YAML, bổ sung:

- **Điều kiện áp dụng có cấu trúc:** loại đường (cao tốc, đô thị, ngoài đô thị), cấp, tốc độ, địa hình, loại kết cấu, vai trò tuyến.
- **Ngưỡng dạng bảng có nội suy** (như siêu cao theo bán kính) và **dạng công thức** (như đoạn chêm 6·V, 2·V), công thức chạy trong bộ tính an toàn, không dùng `eval`.
- **Nguồn đầy đủ:** văn bản, điều, bảng, trang, trích nguyên văn, mã băm tệp gốc.
- **Vòng đời:** `draft` → `verified` → `retired`, kèm `approved_by`, `approved_at`, `content_hash`. Đổi giá trị hoặc điều kiện thì tự về `draft`.
- **Hồ sơ tiêu chuẩn áp dụng** (`standard_profile`): danh sách bộ luật theo văn bản mà dự án đã chọn.
- **Gói luật mới:** `do_thi_v1` (TCVN 13592:2022), `cau_v1` (TCVN 11823:2017: bố trí chung, tĩnh không, dốc cầu dẫn), `va_cham_v1` (khoảng cách tới công trình hiện hữu), `phap_ly_v1` (thành phần hồ sơ, hiệu lực văn bản viện dẫn).

### 4.4 Luồng xử lý đầy đủ

1. Tạo dự án: tên, vị trí sơ bộ, loại công trình, hồ sơ tiêu chuẩn áp dụng, hệ tọa độ và hệ cao độ.
2. Tải tệp. Hệ thống nhận dạng loại, chọn bộ đọc, tách trang, lớp, đối tượng.
3. Đọc hồ sơ → `InfraModel` nháp + danh sách trường cần người xác nhận, kèm hình vùng nguồn.
4. Kỹ sư xác nhận hoặc sửa trường trên giao diện song song "ảnh gốc ↔ giá trị".
5. Chọn hoặc xác nhận vị trí: hai điểm neo trên bản đồ, hoặc tọa độ VN-2000 trong hồ sơ. Kiểm tra múi chiếu bằng ranh giới tỉnh thật.
6. Tải gói hiện trạng cho vùng: DEM, nhà, đường, đường sắt và metro, sông, ranh giới, quy hoạch nếu có. Ghi ngày dữ liệu.
7. Dựng 3D: thân đường, cầu, trụ, mố, cầu dẫn, tường chắn. Đặt vào bản đồ.
8. Kiểm định kỹ thuật: luật hình học, tĩnh không, va chạm 3D với hiện trạng, tầm nhìn, kết cấu sơ bộ.
9. Thanh tra pháp lý: văn bản viện dẫn còn hiệu lực không, thành phần hồ sơ đủ không, công trình có vượt chỉ giới, ranh giới không. Mỗi kết luận có trích dẫn đã kiểm.
10. Mô phỏng giao thông trước và sau nếu có số liệu.
11. Tối ưu: sinh phương án, chạy lại bước 7–10 cho từng phương án, giữ phương án không vi phạm, xếp theo các mục tiêu.
12. Báo cáo thẩm tra hợp nhất + bản vẽ đề xuất + danh sách phần chưa kiểm. Người có chứng chỉ duyệt và ký.

### 4.5 Công nghệ

| Lớp | Giữ | Thêm | Lý do |
|---|---|---|---|
| Backend | FastAPI, SQLAlchemy, pydantic, job queue | Chia module `infra/`, `site/`, `structures/`, `legal/`, `traffic/`, `optimize/` | Hai agent làm song song không dẫm nhau |
| CSDL | SQLite dev, Postgres prod | PostGIS cho lớp hiện trạng | Truy vấn không gian cho va chạm và ranh giới |
| Tệp | `LocalFileStorage` | Lưu trữ kiểu S3 (MinIO tự chạy) | Mô hình, ô 3D Tiles, tệp gốc lớn |
| Đọc tệp | lxml, ezdxf, PyMuPDF | ifcopenshell, bộ đổi DWG → DXF, OCR, mô hình thị giác qua `LLMProvider` | Giữ nguyên tắc có bản Fake |
| 3D | trimesh, GLB | IFC 4.3 xuất ra, 3D Tiles cho mô hình lớn | Trao đổi với Civil 3D, OpenRoads |
| Bản đồ | CesiumJS, resium | Google Photorealistic 3D Tiles hoặc OSM Buildings, lớp metro và sông | Cần cho va chạm và hiển thị như thật |
| Kết cấu | — | OpenSeesPy | Mã nguồn mở, đã có nghiên cứu agent dùng |
| Giao thông | — | SUMO (sumolib, TraCI) | Mã nguồn mở, nhập OSM |
| Tối ưu | — | Thư viện tối ưu đa mục tiêu cho Python | Không tự viết thuật toán tối ưu |
| CI | — | GitHub Actions: pytest, ruff, build frontend, E2E | Bắt buộc khi có hai agent 24/7 |

**Giấy phép cần bạn quyết:** bộ đổi DWG (ODA File Converter có điều khoản riêng, LibreDWG là GPL), Google Map Tiles API (tính phí theo lượt, có điều khoản hiển thị), Cesium ion (gói miễn phí giới hạn), Xbim.IDS.Validator (cấm thương mại nếu không mua).

---

## 5. Kịch bản thử nghiệm chính: cầu vượt Láng – Nguyễn Trãi

### 5.1 Vì sao chọn

Láng và Nguyễn Trãi gặp nhau tại Ngã Tư Sở, cùng Trường Chinh và Tây Sơn. Đây là nút đô thị chật. Đã có công trình khác mức, tuyến metro 2A Cát Linh – Hà Đông đi trên cao dọc Nguyễn Trãi, sông Tô Lịch chạy dọc đường Láng. Một bản thiết kế cầu vượt ở đây buộc hệ thống phải xử lý đủ: đường đô thị, kết cấu cầu, tĩnh không, va chạm với công trình hiện hữu, sông, không gian cầu dẫn và luồng giao thông. **Hiện trạng chi tiết phải được kỹ sư xác nhận bằng khảo sát.** Mô tả ở đây chỉ để chọn kịch bản.

### 5.2 Người dùng làm gì

1. Tạo dự án "Cầu vượt Ngã Tư Sở – phương án thử", chọn Hà Nội. Hệ thống điền hệ tọa độ VN-2000 theo kinh tuyến trục Hà Nội và hồ sơ tiêu chuẩn đô thị + cầu.
2. Tải hồ sơ: mặt bằng DXF hoặc PDF, trắc dọc PDF, mặt cắt ngang, bố trí chung cầu.
3. Xác nhận các trường hệ thống đọc được.
4. Trên bản đồ 3D, chọn điểm đầu và điểm cuối cầu, hoặc để hệ thống khớp theo tọa độ trong hồ sơ.
5. Xem mô hình 3D cầu đặt giữa nhà cửa, metro, sông.
6. Đọc danh sách phát hiện. Bấm từng dòng để camera bay tới.
7. Bấm "Đề xuất phương án". Xem 3–5 phương án có bảng so sánh.
8. Xuất báo cáo thẩm tra và bản vẽ phương án chọn.

### 5.3 Hệ thống phải phát hiện được

| Nhóm | Phát hiện mong đợi | Vai |
|---|---|---|
| Va chạm | Trụ, dầm hoặc cầu dẫn chạm cầu cạn metro 2A hay công trình khác mức hiện có | Kiểm định |
| Tĩnh không | Khoảng trống dưới đáy dầm so với yêu cầu cho đường bên dưới và so với metro | Kiểm định |
| Hình học | Dốc dọc cầu dẫn, bán kính đứng, chiều dài cầu dẫn so với khoảng cách tới nút lân cận | Kiểm định |
| Mặt cắt | Bề rộng làn, số làn, lề, dải phân cách theo TCVN 13592:2022 | Kiểm định |
| Không gian | Thân cầu, tường chắn vượt chỉ giới đường đỏ hay ranh giới mặt bằng | Pháp lý |
| Sông | Trụ hoặc móng lấn lòng sông Tô Lịch, ảnh hưởng thoát nước | Kiểm định, pháp lý |
| Hồ sơ | Văn bản viện dẫn hết hiệu lực, thiếu thành phần hồ sơ | Pháp lý |
| Giao thông | Độ trễ, hàng chờ trước và sau khi có cầu ở giờ cao điểm | Giao thông |
| Phần chưa kiểm | Công trình ngầm, địa chất, kết cấu chi tiết | Báo cáo |

### 5.4 Dữ liệu cần cho kịch bản

- DEM tốt hơn 30 m cho nội đô Hà Nội. Copernicus GLO-30 là DSM, có cả nhà và cây, không dùng được cho cao độ mặt đường.
- Nhà 3D (Google 3D Tiles nếu phủ Hà Nội, nếu không thì OSM Buildings).
- Hình học metro 2A, công trình khác mức hiện có, sông Tô Lịch, đường hiện hữu.
- Chỉ giới đường đỏ, quy hoạch phân khu khu vực.
- Số liệu đếm xe theo hướng rẽ giờ cao điểm.
- Ít nhất một bộ hồ sơ cầu vượt đô thị thật đã ẩn danh, có đánh giá của kỹ sư để làm đáp án.

---

## 6. Lộ trình theo giai đoạn

Thời gian tính từ khi Dot và Duet bắt đầu chạy. Các giai đoạn chồng lấn nhau. Mỗi giai đoạn liệt kê việc của bạn vì đó thường là đường găng.

### GĐ0 · Ổn định nền móng (tuần 1–3)

**Mục tiêu:** hai agent làm việc 24/7 mà `main` không vỡ, dữ liệu không mất, chạy được trên máy mới.

| Mã | Hạng mục | Đầu ra | Nghiệm thu |
|---|---|---|---|
| G0-01 | CI GitHub Actions | `pytest`, `ruff`, `npm run build` chạy mỗi PR | PR đỏ không merge được |
| G0-02 | Viết lại `AGENTS.md` cho chế độ 24/7 | Quy định nhánh, PR, review chéo, đường dẫn sở hữu | Có trong [file phân công](PHAN_CONG_DOT_DUET.md) |
| G0-03 | Sửa đường dẫn tuyệt đối trong `docs/drawing/tasks/*.md` | Lệnh test chạy từ gốc repo | Agent mới chạy được ngay |
| G0-04 | Kho dữ liệu ngoài Git cho `data/drawing` | Repo dữ liệu riêng hoặc lưu trữ đối tượng, có manifest, mã băm | Clone + tải dữ liệu tái tạo đúng `archive.py verify` |
| G0-05 | ROADMAP M1: sửa `archive.py verify` cộng sai số bản ghi | Test thay số dòng không thay nội dung | Mọi ca sai trong ROADMAP M1 bị bắt |
| G0-06 | ROADMAP M2: chế độ demo và chế độ đã duyệt | Bỏ `allow_unverified=True` ghi cứng, truyền chế độ từ dự án tới Excel | Năm trạng thái hiển thị riêng |
| G0-07 | ROADMAP M3: chỉ mục DB cho dự án, phiên bản, lần chạy | `GET /drawing/projects`, lịch sử chạy | Tải A rồi B, A xong sau, vẫn xem đúng B |
| G0-08 | Docker Compose chạy thật trong CI | Khói thử `docker compose up` + `/health` | Đạt trong CI |
| G0-09 | Test frontend tối thiểu và E2E chạy trong CI | Playwright với XML và DXF mẫu | 8 và 3 phát hiện như STATUS |

**Việc của bạn:** cấp quyền push cho hai agent, bật bảo vệ nhánh `main`, chọn nơi lưu dữ liệu, bắt đầu tìm chuyên gia dò ngưỡng.

### GĐ1 · Mô hình chung và đặt công trình lên bản đồ thật (tuần 3–10)

**Mục tiêu:** đặt một cầu vượt dựng theo tham số vào Ngã Tư Sở trên bản đồ 3D, thấy va chạm.

| Mã | Hạng mục | Đầu ra | Nghiệm thu |
|---|---|---|---|
| G1-01 | `InfraModel` v2 + chuyển đổi từ `RoadModel` | Schema, JSON Schema cho frontend, bộ chuyển đổi | 320 test cũ vẫn xanh, mô hình cũ đọc được |
| G1-02 | Nguồn gốc từng trường | `provenance` lưu và hiển thị | Mọi số trong Excel truy được nguồn |
| G1-03 | Dịch vụ hiện trạng `site/` | Gói dữ liệu theo vùng: DEM, đường, nhà, đường sắt và metro, sông, có ngày dữ liệu | Gói Hà Nội nội đô tải được, có manifest |
| G1-04 | Bỏ khung OSM Hà Nam ghi cứng | Kiểm tra độ phủ theo gói hiện trạng | G-CROSS chạy ở Hà Nội |
| G1-05 | Ranh giới tỉnh thật + kinh tuyến trục theo tỉnh | Thay `in_vietnam` và bảng 8 tỉnh | Chọn sai múi chiếu bị phát hiện trong nội địa |
| G1-06 | Bộ dựng cầu theo tham số v1 | Dầm giản đơn, trụ, mố, cầu dẫn tường chắn → GLB | Kích thước GLB khớp tham số ± 1 cm |
| G1-07 | Công cụ đặt công trình | Hai điểm neo, khớp theo tim đường hiện hữu, xoay, nâng | Đặt cầu đúng vị trí trong 2 phút |
| G1-08 | Lớp nhà 3D và metro trên Cesium | 3D Tiles hoặc OSM Buildings, lớp metro 2A | Hiển thị được, có ghi chú nguồn |
| G1-09 | Kiểm va chạm 3D và tĩnh không hình học | Luật `va_cham_v1`, phát hiện với vị trí, khoảng cách | Ca gài va chạm bị bắt, ca sạch không báo |
| G1-10 | Xuất IFC 4.3 | IfcAlignment + IfcBridge tối thiểu | Qua buildingSMART validate mức cú pháp, lược đồ |

**Việc của bạn:** kiểm tra độ phủ Google 3D Tiles tại Hà Nội và quyết định có trả phí không; tìm nguồn chỉ giới đường đỏ; xin hoặc mua DEM nội đô tốt hơn.

### GĐ2 · Đọc mọi dạng tệp (tuần 8–18)

**Mục tiêu:** từ tệp thật ra `InfraModel` có nguồn gốc, người xác nhận nhanh.

| Mã | Hạng mục | Đầu ra | Nghiệm thu |
|---|---|---|---|
| G2-01 | Bộ dữ liệu chuẩn 30 hồ sơ | Hồ sơ thật ẩn danh, đáp án từng trường do kỹ sư lập, tách tập phát triển và nghiệm thu | Có quyền sử dụng bằng văn bản |
| G2-02 | IFC 4.3 vào (T12) | IfcAlignment, IfcBridge → `InfraModel` | 3 điểm khống chế đúng vị trí |
| G2-03 | PDF vector (T11) | Khung tên, bảng yếu tố cong, cao độ, kích thước, có vùng nguồn | Đúng ≥ 98% trường trên tập nghiệm thu, còn lại bị đánh dấu chứ không đoán |
| G2-04 | DWG | Đổi sang DXF rồi đọc | Tùy giấy phép bạn chọn |
| G2-05 | DXF đầy đủ | Ánh xạ layer tự do, trắc dọc, mặt cắt, xem trước ánh xạ | 2 nguồn thiết kế độc lập |
| G2-06 | PDF scan và ảnh | OCR + mô hình thị giác, luôn ở hàng chờ xác nhận | Không trường nào vào tính toán khi chưa xác nhận |
| G2-07 | Bảng Excel, thuyết minh Word | Nối module `ingest` và `review/params.py` có sẵn | Thông số trích được gắn vào mô hình |
| G2-08 | Giao diện xác nhận trường | Ảnh gốc cạnh giá trị, phím tắt, xác nhận hàng loạt | Kỹ sư xác nhận 100 trường dưới 10 phút |
| G2-09 | Đối chiếu chéo giữa các bản vẽ | Bình đồ, trắc dọc, bố trí chung cùng lý trình phải khớp | Lệch bị báo thành phát hiện |

**Việc của bạn:** xin hồ sơ thật từ đơn vị tư vấn, ký thỏa thuận sử dụng, nhờ kỹ sư lập đáp án.

### GĐ3 · Kiểm định kỹ thuật và thanh tra pháp lý (tuần 10–24)

**Mục tiêu:** bộ luật đô thị và cầu có ngưỡng **đã duyệt**, pháp lý nối vào kết quả bản vẽ.

| Mã | Hạng mục | Đầu ra | Nghiệm thu |
|---|---|---|---|
| G3-01 | Bộ luật v2 (mục 4.3) | Bảng, công thức, vòng đời, hồ sơ tiêu chuẩn | Test ngay dưới, bằng, trên mỗi ngưỡng |
| G3-02 | Giao diện duyệt ngưỡng | Chuyên gia xem trang PDF gốc cạnh luật nháp, bấm duyệt, ký tên | `verified_by` chỉ đổi qua giao diện này |
| G3-03 | Giải 6 mâu thuẫn | Phiếu riêng từng mâu thuẫn, kết luận theo hồ sơ tiêu chuẩn | Chuyên gia duyệt |
| G3-04 | Gói luật đô thị `do_thi_v1` | Theo TCVN 13592:2022 | Chuyên gia duyệt |
| G3-05 | Gói luật cầu `cau_v1` | Bố trí chung, tĩnh không, dốc cầu dẫn theo TCVN 11823:2017 | Chuyên gia duyệt |
| G3-06 | Tầm nhìn | Tầm nhìn dừng xe trên đường cong đứng và nằm, có vật cản 3D | Đối chiếu tính tay 5 ca |
| G3-07 | Thanh tra pháp lý `legal/` | Hiệu lực văn bản viện dẫn trong bản vẽ, thành phần hồ sơ theo văn bản hiện hành, chỉ giới, ranh giới | Mỗi kết luận có trích dẫn qua verifier |
| G3-08 | Nạp văn bản gốc | 6 PDF chính thức trong `official-pdfs.json` + TCVN 13592, TCVN 11823 có nguồn hợp pháp | Vào kho `legal_corpus`, đồ thị hiệu lực cập nhật |
| G3-09 | Kết cấu sơ bộ | OpenSeesPy cho dầm giản đơn, nhãn "sơ bộ, cần tính toán chi tiết" | Đối chiếu 3 ca tính tay |
| G3-10 | Báo cáo thẩm tra hợp nhất | Kỹ thuật + pháp lý + phần chưa kiểm + nguồn và phiên bản | Đối chiếu ba dòng ngẫu nhiên UI ↔ API ↔ Excel ↔ nguồn |

**Việc của bạn:** thuê hoặc mời chuyên gia cầu đường duyệt ngưỡng, mua bản TCVN hợp pháp, quyết định danh sách văn bản pháp lý ưu tiên.

### GĐ4 · Tối ưu và giao thông (tuần 18–32)

| Mã | Hạng mục | Đầu ra | Nghiệm thu |
|---|---|---|---|
| G4-01 | Mạng SUMO từ hiện trạng | Nút đã chỉnh tay hoặc sinh từ `InfraModel`, không dùng thẳng OSM | Kỹ sư giao thông xác nhận mạng |
| G4-02 | Nhập số liệu đếm xe và hiệu chỉnh | Lưu lượng theo hướng rẽ, kiểm tra độ khớp | Ghi rõ tiêu chí khớp đã dùng |
| G4-03 | Mô phỏng trước và sau | Độ trễ, hàng chờ, thời gian đi theo hướng | Báo cáo có khoảng dao động qua nhiều lần chạy |
| G4-04 | Không gian phương án | Biến: vị trí điểm đầu cuối, số nhịp, chiều dài nhịp, vị trí trụ, dốc cầu dẫn, số làn | Mọi biến có giới hạn từ luật đã duyệt |
| G4-05 | Bộ tối ưu đa mục tiêu | Chi phí sơ bộ, số vi phạm, độ trễ giao thông, diện tích giải phóng mặt bằng | Phương án vi phạm bị loại |
| G4-06 | Giao diện so sánh | Bảng và 3D đặt cạnh nhau, chọn phương án | Kỹ sư chọn được trong 5 phút |
| G4-07 | Xuất bản vẽ đề xuất | DXF, IFC, LandXML + bảng khác biệt so với bản gốc | Mở được trong phần mềm CAD |
| G4-08 | Đơn giá sơ bộ | Bảng đơn giá do bạn cung cấp, không để LLM đoán giá | Có nguồn đơn giá |

**Việc của bạn:** lấy số liệu đếm xe, cung cấp đơn giá sơ bộ, nhờ kỹ sư giao thông xác nhận mạng mô phỏng.

### GĐ5 · Thử nghiệm thực tế và mở rộng (tuần 28–52)

- Thử nghiệm mù với 1–2 đơn vị tư vấn: hệ thống và kỹ sư cùng thẩm tra một hồ sơ, so kết quả theo từng loại lỗi.
- Đo thời gian có và không có công cụ trên cùng hồ sơ.
- Mở rộng: nút giao khác mức nhiều nhánh, hầm chui, cầu lớn, đường ngoài đô thị.
- LLM chạy cục bộ cho hồ sơ mật.
- Hồ sơ pháp lý sản phẩm: điều khoản sử dụng ghi rõ "công cụ hỗ trợ", trách nhiệm thuộc người ký.

### Tóm tắt mốc

| Tháng | Bạn sẽ thấy |
|---|---|
| 1 | CI xanh, hai agent làm song song, dữ liệu không mất, chế độ demo và đã duyệt tách riêng |
| 2–3 | Cầu vượt tham số đặt ở Ngã Tư Sở trên bản đồ 3D, có phát hiện va chạm |
| 4–5 | Tải PDF hoặc IFC thật, xác nhận trường, ra mô hình 3D |
| 6 | Luật đô thị và cầu đã có chuyên gia duyệt, báo cáo thẩm tra hợp nhất |
| 8 | Mô phỏng giao thông trước và sau, 3–5 phương án tối ưu có so sánh |
| 12 | Thử nghiệm mù với đơn vị tư vấn, số đo độ đúng thật |

---

## 7. Kế hoạch dữ liệu

Dữ liệu là đường găng. Phần lớn không lấy được bằng agent mà cần bạn liên hệ, mua hoặc xin phép.

| Dữ liệu | Dùng cho | Nguồn khả dĩ | Quyền và lưu ý | Ai lấy | Ưu tiên |
|---|---|---|---|---|---|
| Văn bản luật, nghị định, thông tư | Pháp lý | Cổng văn bản Chính phủ (đã có danh sách 6 PDF) | Công khai | Dot tải, Duet chuẩn hóa | Cao |
| TCVN 13592, 11823, 5729, 4054 | Ngưỡng | Mua bản chính thức | **Có bản quyền.** Chỉ nạp bản hợp pháp, không đưa vào chỉ mục công khai | Bạn mua | Cao |
| QCVN 117:2024, QCVN 41:2024 | Ngưỡng | Ban hành kèm thông tư, bản trên cổng cơ quan nhà nước | Công khai theo thông tư | Dot | Cao |
| Hồ sơ bản vẽ thật | Bộ đọc, đáp án | Đơn vị tư vấn, trường đại học | Thỏa thuận bằng văn bản, ẩn danh | Bạn | Rất cao |
| Đáp án lỗi trên hồ sơ thật | Đo độ đúng | Kỹ sư thẩm tra | Trả công | Bạn | Rất cao |
| DEM nội đô | Cao độ, taluy | Cơ quan đo đạc bản đồ, dữ liệu LiDAR nếu có | Có thể phải mua | Bạn | Trung bình |
| Nhà 3D | Hiển thị, va chạm | Google 3D Tiles, OSM Buildings | Google tính phí, OSM theo ODbL | Dot | Cao |
| Metro, đường sắt, sông | Va chạm | OSM, hồ sơ dự án metro | Kiểm tra độ chính xác vị trí | Dot | Cao |
| Chỉ giới, quy hoạch | Pháp lý | Cổng quy hoạch của thành phố, sở chuyên ngành | Thường chỉ có ảnh, cần số hóa | Bạn tìm, Dot số hóa | Cao |
| Đếm xe theo hướng rẽ | Giao thông | Sở quản lý giao thông, đếm từ video | Có thể tự đếm từ camera hợp pháp | Bạn | Trung bình |
| Đơn giá sơ bộ | Tối ưu | Đơn giá địa phương, suất vốn đầu tư | Ghi nguồn và năm | Bạn | Trung bình |
| Công trình ngầm | Va chạm | Đơn vị quản lý hạ tầng | Thường không công khai. Báo cáo ghi rõ "chưa kiểm" | Bạn | Thấp |

---

## 8. Đo lường và nghiệm thu

| Vai | Chỉ số | Ngưỡng đề xuất để lên mức tự động tiếp theo |
|---|---|---|
| Đọc hồ sơ | Độ đúng từng trường, tỷ lệ trường bị đánh dấu thay vì đoán | ≥ 98% trường đúng trên tập nghiệm thu, **0 trường sai mà không bị đánh dấu** |
| Dựng hình | Sai số vị trí tại điểm khống chế | Ngang và cao độ dưới sai số kỹ sư chấp thuận trước khi đo |
| Kiểm định | Recall, precision theo từng luật trên hồ sơ có đáp án | Recall ≥ 95% cho luật mức cao, báo cáo riêng TP, FP, FN |
| Pháp lý | Tỷ lệ trích dẫn đúng nguyên văn, tỷ lệ kết luận được chuyên gia đồng ý | Trích dẫn 100% qua verifier, đồng ý ≥ 90% |
| Giao thông | Độ khớp mô phỏng với số liệu đếm | Theo tiêu chí hiệu chỉnh kỹ sư giao thông chọn trước |
| Tối ưu | Phương án đề xuất có tốt hơn bản gốc theo mọi mục tiêu đã khai báo | Báo cáo số phương án trội hơn, không chỉ phương án tốt nhất |
| Vận hành | Thời gian xử lý trung vị và p95 theo cỡ hồ sơ | Đo trên máy cố định, nhiều lần |

Quy tắc chung đã có trong ROADMAP M8 nên giữ: mẫu số 0 ghi "chưa đủ mẫu"; kỹ sư chọn ngưỡng nghiệm thu trước khi xem tập giữ lại; không tinh chỉnh trên tập nghiệm thu.

---

## 9. Rủi ro chính

| Rủi ro | Mức | Cách xử lý |
|---|---|---|
| Ngưỡng sai làm hỏng giá trị sản phẩm | Rất cao | Không có luật nào ở chế độ đã duyệt khi chưa có chuyên gia ký. Agent bị cấm sửa `verified_by` |
| Không có hồ sơ thật | Rất cao | Bắt đầu xin ngay từ tuần 1. Song song dùng hồ sơ tự sinh có lỗi gài |
| Mô hình thị giác ảo giác số liệu | Cao | Vùng nguồn + xác nhận người + đối chiếu chéo giữa các bản vẽ |
| Hai agent 24/7 làm vỡ `main` hoặc lệch hướng | Cao | CI bắt buộc, review chéo, sở hữu đường dẫn, báo cáo ngày, bạn duyệt hợp đồng |
| Bản quyền TCVN, dữ liệu bản đồ | Cao | Trường `license` bắt buộc, không nạp bản không rõ nguồn, đọc điều khoản Google và Cesium |
| Hồ sơ mật gửi ra API ngoài | Cao | Giữ nguyên tắc 5, thêm LLM cục bộ ở GĐ5 |
| Văn bản pháp luật thay đổi | Trung bình | Đồ thị hiệu lực, báo cáo ghi ngày áp dụng, Dot quét văn bản mới hằng tuần |
| Chi phí API, bản đồ tăng | Trung bình | Ngân sách ngày cho từng agent, prompt caching đã có, ô bản đồ lưu đệm |
| Kỳ vọng "thay thế hoàn toàn" | Trung bình | Báo cáo theo thang L0–L4, mỗi báo cáo ghi rõ người chịu trách nhiệm |

---

## 10. Việc chỉ bạn làm được

Agent không thay được các việc này. Đây là lịch làm việc của bạn, khoảng 30–60 phút mỗi ngày cộng các buổi gặp chuyên gia.

1. **Cấp quyền và bí mật:** quyền push cho Dot và Duet, khóa API, token bản đồ. Không dán bí mật vào chat hay repo.
2. **Duyệt hợp đồng:** mọi thay đổi `InfraModel`, `Violation`, `AGENTS.md`.
3. **Duyệt ngưỡng:** tự dò hoặc thuê chuyên gia. Chỉ người mới được đổi `verified_by`.
4. **Dữ liệu:** xin hồ sơ thật, mua TCVN, DEM, số liệu đếm xe, đơn giá.
5. **Giấy phép:** DWG, Google 3D Tiles, Cesium ion, các thư viện có điều kiện thương mại.
6. **Ưu tiên:** đọc báo cáo ngày, sắp lại thứ tự backlog khi cần.
7. **Triển khai:** quyết định khi nào đưa lên máy chủ thật và cho người ngoài dùng.

---

## 11. 30 ngày đầu

- [ ] Ngày 1: đọc hai file kế hoạch, sửa giả định sai, cấp quyền push, bật bảo vệ `main`.
- [ ] Ngày 1: dán prompt khởi động cho Dot và Duet (trong [file phân công](PHAN_CONG_DOT_DUET.md)).
- [ ] Ngày 2–3: duyệt PR CI và `AGENTS.md` mới.
- [ ] Tuần 1: gửi thư xin hồ sơ bản vẽ thật tới ít nhất 3 đơn vị tư vấn hoặc trường đại học.
- [ ] Tuần 1: mua TCVN 13592:2022 và TCVN 11823:2017 từ nguồn chính thức.
- [ ] Tuần 2: chốt chuyên gia dò ngưỡng, hẹn buổi đầu cho 6 mâu thuẫn.
- [ ] Tuần 2: kiểm tra độ phủ Google 3D Tiles tại Hà Nội, quyết định nguồn nhà 3D.
- [ ] Tuần 3: xem demo `InfraModel` v2 và gói hiện trạng Hà Nội.
- [ ] Tuần 4: xem cầu tham số đầu tiên đặt ở Ngã Tư Sở. Điều chỉnh lộ trình GĐ1–GĐ2.

---

## Nguồn tham khảo

Repo: README.md, AGENTS.md, BAT_DAU.md, docs/architecture.md, docs/evaluation.md, docs/drawing/{PLAN,ROADMAP,STATUS,ANTI}.md, docs/drawing/research/thresholds-raw.md, rules/cao_toc_v1.yaml, mã trong backend/app và frontend/src.

Web (tra cứu 16/12/2026):

- [Purdue Polytechnic: tự động hóa mô hình cầu 3D](https://polytechnic.purdue.edu/newsroom/purdue-polytechnic-researchers-automate-3d-bridge-modeling-reduce-engineering-time)
- [Purdue: Methods to Semi-Automatically Generate 3D Bridge Models from 2D PDF Drawings](https://licensing.prf.org/product/methods-to-semi-automatically-generate-3d-bridge-models-from-2d-pdf-drawings)
- [Fraunhofer IPM Plan2Model](https://www.ipm.fraunhofer.de/en/bu/object-shape-detection/applications/construction-smart-city/plan2model.html)
- [ORNL: tái tạo BIM cầu dựa trên IFC bán tự động](https://impact.ornl.gov/en/publications/semiautomatic-ifc-based-bim-reconstruction-for-as-designed-bridge-2/)
- [MechVQA (arXiv 2605.30794)](https://arxiv.org/pdf/2605.30794)
- [Multi-stage hybrid framework đọc bản vẽ (arXiv 2510.21862)](https://arxiv.org/pdf/2510.21862)
- [LLM + BIM kiểm tra tuân thủ (arXiv 2506.20551)](https://arxiv.org/abs/2506.20551v1)
- [Vòng kín nhiều agent cho thiết kế kết cấu (arXiv 2608.07978)](https://arxiv.org/pdf/2608.07978)
- [Thiết kế lan can bê tông nhiều agent (arXiv 2606.12040)](https://arxiv.org/pdf/2606.12040)
- [Agentic structural analysis of bridges (Liu và cộng sự)](https://www.taylorfrancis.com/chapters/oa-edit/10.1201/9781003778677-310/agentic-structural-analysis-bridges-using-large-language-models-jiachen-liu-ziheng-geng-zhipeng-li-minghui-cheng)
- [BrDSL: sinh đặc tả cầu bằng LLM và kiểm FEM](https://trid.trb.org/View/2685234)
- [IFC 4.3 IfcAlignment](https://ifc43-docs.standards.buildingsmart.org/IFC/RELEASE/IFC4x3/HTML/lexical/IfcAlignment.htm), [OSArch: IFC alignment](https://wiki.osarch.org/ifc-industry-foundation-classes-ifc-alignment/)
- [buildingSMART validate](https://github.com/buildingSMART/validate), [IDS Audit tool](https://github.com/buildingSMART/IDS-Audit-tool), [IDS developer guide](https://github.com/buildingSMART/IDS/blob/master/Documentation/developer-guide.md), [Xbim.IDS.Validator](https://www.github.com/xBimTeam/Xbim.IDS.Validator), [IFC Rail unit test reference code](https://github.com/bSI-RailwayRoom/IFC-Rail-Unit-Test-Reference-Code)
- [Autodesk InfraWorks](https://www.autodesk.com/ae/products/infraworks), [InfraWorks 2026 release notes](https://help.autodesk.com/cloudhelp/ENU/IWWhatsNew/files/ReleaseNotesLandingPage/ReleaseNotesInPreviousReleases/IWWhatsNew_ReleaseNotesLandingPage_ReleaseNotesInPreviousReleases_ReleaseNotes2026_html.html)
- [OpenRoads Designer 2026](https://www.bentley.com/en/blog/openroads-designer-2026-and-the-roads-behind-the-summer-of-football/), [Cesium: Unlock design intelligence (2026)](https://cesium.com/blog/2026/06/30/unlock-design-intelligence/)
- [Google Photorealistic 3D Tiles](https://developers.google.com/maps/documentation/tile/3d-tiles?hl=vi), [Photorealistic 3D Tiles trong Cesium ion](https://cesium.com/blog/2023/10/26/photorealistic-3d-tiles-in-cesium-ion/)
- [SUMO](https://www.eclipse.org/community/eclipse_newsletter/2017/august/article2.php), [TU Dresden: chuyển OSM sang mạng mô phỏng](https://nsm.inf.tu-dresden.de/bib/meng2022topologypreserving/meng2022topologypreserving.pdf), [CrossFlow (arXiv 2508.10733)](https://arxiv.org/abs/2508.10733), [DLR SUMO 2024](https://sumo.dlr.de/pdf/2024/1-2.pdf)
- [GA tối ưu tuyến 3D](https://www.academia.edu/121074489/A_Genetic_Algorithm_Approach_to_a_3D_Highway_Alignment_Development), [Tối ưu đa mục tiêu thiết kế đường (arXiv 1602.01379)](https://ar5iv.arxiv.org/html/1602.01379), [Tối ưu bình đồ trong hành lang (arXiv 1507.02714)](https://arxiv.org/pdf/1507.02714)
- [Luật Xây dựng 135/2025/QH15 hiệu lực](https://thuvienphapluat.vn/phap-luat-nha-dat/luat-xay-dung-2025-luat-so-1352025qh15-co-hieu-luc-tu-khi-nao-13359.html), [Bộ Xây dựng: tài liệu giới thiệu Luật Xây dựng](https://www.moc.gov.vn/Images/editor/files/Phobienphapluat/2026/Tai%20lieu%20gioi%20thieu%20noi%20dung%20co%20ban%20cua%20Luat%20XD.pdf), [Hội nghị phổ biến Luật Xây dựng 2025](https://moc.gov.vn/pl/tin-tuc/486/bo-xay-dung-to-chuc-hoi-nghi-pho-bien-luat-xay-dung-nam-2025-va-cac-van-ban-qppl-quy-dinh-chi-tiet-thi-hanh.aspx)
- [TCVN 13592:2022 (Sở GTVT TP.HCM)](https://sgtvt.hochiminhcity.gov.vn/Files/1032/01-TCVN%2013592_2022_%C4%90%C6%B0%E1%BB%9Dng%20%C4%91%C3%B4%20th%E1%BB%8B_Y%C3%AAu%20c%E1%BA%A7u%20thi%E1%BA%BFt%20k%E1%BA%BF%20(1).pdf), [TCVN 11823-2:2017](https://caselaw.vn/van-ban-phap-luat/344256-tieu-chuan-quoc-gia-tcvn-11823-2-2017-ve-thiet-ke-cau-duong-bo-phan-2-tong-the-va-dac-diem-vi-tri-nam-2017), [TCVN 14478:2025](https://thuvienphapluat.vn/TCVN/Giao-thong/TCVN-14478-2025-Kiem-dinh-cau-duong-bo-922016.aspx), [QCVN 07:2023/BXD](https://caselaw.vn/van-ban-phap-luat/462977-quy-chuan-ky-thuat-quoc-gia-qcvn-07-2023-bxd-ve-he-thong-cong-trinh-ha-tang-ky-thuat-phan-1-10-nam-2023)
