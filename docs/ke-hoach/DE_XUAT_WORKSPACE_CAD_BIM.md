# Đề xuất nâng cấp TCVN-Copilot: Không gian thiết kế CAD/BIM 2D–3D

**Ngày:** 23/12/2026 · **Tác giả:** Dot · **Trạng thái:** Đề xuất chờ chủ dự án và Claude/Duet duyệt.  
**Liên quan:** #92 (3D/UX/performance), #59 (giao cắt), #10 (hiện trạng), #9 (InfraModel), #23 (luật), #85 (kho chuyên môn). Cơ sở trạng thái: main `8ea3ee2` và lượt QA trình duyệt 23/12. Đây không phải thay đổi luật, kiến trúc đã duyệt hay hồ sơ thi công.

## 1. Mục tiêu sản phẩm

Chuyển màn hình Duyệt bản vẽ từ một bản đồ kèm danh sách lỗi thành **workstation kỹ thuật số cho kỹ sư giao thông và xây dựng**. Một mô hình có thông số, định danh cấu kiện và nguồn gốc; nhiều cách quan sát đồng bộ, không tạo hai mô hình độc lập để vẽ đẹp. Kỹ sư xem và đo được công trình trong hình chiếu kỹ thuật, kiểm tra mặt cắt ở bất kỳ lý trình/hướng hợp lệ, đọc bản vẽ gốc, kiểm lỗi định lượng; khi cần báo cáo hoặc trình bày, chuyển sang phối cảnh công trình đã hoàn thành. Trước mắt ưu tiên đường và cầu, sau mở rộng nhà, hầm, nút giao và công trình khác bằng mô-đun.

**Bốn trải nghiệm chính:**

| | Kỹ thuật (CAD/BIM) | Trình bày / phối cảnh |
|---|---|---|
| **2D** | Bình đồ, trắc dọc, mặt cắt ngang, mặt đứng, chi tiết, bản vẽ nhiều khung đúng tỷ lệ | Tổng mặt bằng có màu, mặt đứng tô vật liệu, hình cắt tô màu, hiện trạng/phương án trên bản đồ hoặc nền trắng |
| **3D** | Orthographic/isometric, wireframe, khuất nét, solid có cạnh, cắt khối, cấu kiện, tọa độ/đo | Perspective, vật liệu, bóng nắng, cây/xe/vạch sơn, góc nhìn trên cao và tầm mắt, so trước–sau, bay theo tuyến |

Không dùng phối cảnh để đo kích thước. Không gọi ảnh tô màu là bản vẽ thi công. Không sinh cấu kiện nếu đầu vào thiếu mà không gắn nhãn giả định.

Hiện tại đã có LandXML, DXF bình đồ, PDF vector có xác nhận, IFC 4.3 tim tuyến, GLB thân đường/cầu khối đơn giản, đặt cầu, bản đồ Cesium, kiểm giao cắt và xuất một số định dạng. QA 13/13 luồng E2E đạt nhưng 3D hiển thị cầu bị cắt khung, nhãn chồng, mobile chật. Lượt mẫu cầu khoảng 13,66s trên Chromium WebGL phần mềm có tác vụ chạy đồng thời; chưa có benchmark thiết bị thật. Chưa đọc đủ DXF/PDF mặt cắt, chưa có bộ chi tiết cầu/vật liệu, chưa có luật đường đô thị/cầu được duyệt hay tính chịu lực. Vì vậy **đổi kiến trúc trình xem và biểu diễn dữ liệu trước khi đầu tư trang trí**.

## 2. Khảo sát sản phẩm (tài liệu gốc của nhà cung cấp)

Phương pháp: đọc hướng dẫn chức năng, quy trình dùng, tài liệu kỹ thuật và hình minh họa chính thức; không cài bản thương mại, không chạy thử license, không tuyên bố đã đo hiệu năng của đối thủ. Mọi tính năng dưới đây là nhà sản xuất mô tả, không phải audit độc lập. Thu thập thiết kế tương tác và bài học quy trình, không sao chép UI, thư viện cấu kiện, mã hoặc ngưỡng tiêu chuẩn của sản phẩm.

### Trung Quốc

| Sản phẩm | Tính năng đáng học | Phương án áp dụng cho TCVN-Copilot |
|---|---|---|
| **HintCAD (纬地道路)** — đường/cầu đường | Bình đồ/trắc dọc chỉnh tương tác; template mặt cắt theo đoạn, sinh mặt cắt theo cọc, đất đào đắp; mặt phẳng–dọc–ngang liên hệ mô hình BIM và xuất tờ hàng loạt. | Thanh lý trình là điều khiển chung, thư viện mặt cắt theo phạm vi cọc, chỉnh tham số có preview, tạo bộ bản vẽ từ một phiên bản. [Tài liệu sản phẩm](https://www.hintcad.cn/product/3862.html), [workflow đường](https://www.hintcad.cn/index/solution/3878.html). |
| **HintVR (纬地仿真)** — phối cảnh giao thông | Nhập mô hình đường/cầu, địa hình, phủ ảnh có sẵn, thêm đối tượng bối cảnh và duyệt đường bằng các góc nhìn. | Tách cảnh kỹ thuật khỏi cảnh hoàn thiện, bay theo tim hoặc góc mắt người, ảnh/video từ mô hình xác định. Không coi xe chạy trang trí là tính toán giao thông. [Tài liệu HintVR](https://www.hintcad.cn/index.php/index/product/4005.html). |
| **Glodon 数维桥梁设计** — BIM cầu tham số | Danh mục cấu kiện có hình chiếu mặt bằng, đứng, ngang; bảng tham số kèm hình xem trước; kết cấu thay đổi theo tuyến, độ dốc ngang và bố trí nhịp. Xuất hình theo phạm vi hỗ trợ. | Thư viện dầm/trụ/mố/lan can/mặt cầu có sơ đồ và thông số; đặt theo cọc và phương; thay tham số cập nhật phần phụ thuộc, không sửa tay ba bản vẽ. [Hướng dẫn sản phẩm](https://www.glodon.com/product/451). |
| **BridgeMaster (桥梁大师, 跨世纪)** — CAD cầu | Thiết kế tham số, bộ bản vẽ cấu kiện và tọa độ cọc, sinh đồng loạt từ dữ liệu tuyến. | Bộ bản vẽ bố trí chung, nhịp/trụ/mố, tọa độ cọc và khung tên từ dữ liệu xác nhận; phiên bản & danh sách sheet. Không tự động chọn tiêu chuẩn nước ngoài. [BridgeMaster](https://www.ksj.com.cn/cn/bridgemaster/index.html). |
| **YJK BridgeBIM (盈建科)** — cầu và kết cấu | Hãng mô tả mô hình cầu dự ứng lực/đúc sẵn, hộp thép và nền móng; từ hình học sinh mô hình phân tích, bản vẽ. | Định danh cấu kiện và phân biệt mô hình vật lý với mô hình phân tích; chỉ hiển thị kết quả nội lực khi có bài toán và solver được kiểm. [YJK BridgeBIM](https://www.yjk.cn/article/1906/), [hướng dẫn bộ sản phẩm](https://www.yjk.cn/article/2750/). |
| **ZWCAD (中望CAD)** — CAD tổng quát | Model space/paper space, các viewport tỷ lệ riêng; section box và mặt cắt đặt theo hai điểm, mặt có sẵn, hướng chuẩn hoặc hướng nhìn, có thể đổi hướng. | Thanh công cụ mặt cắt 6 hướng/2 điểm/pháp tuyến, đặt tên A–A/B–B, lưu mặt cắt và tờ, thước tỷ lệ, chế độ nền giấy/nền tối. [Section view](https://www.zwsoft.com/user-guide/3d-section-views-in-zwcad), [viewport/layout](https://www.zwsoft.com/user-guide/space-viewports-3d-views-in-zwcad). |

### Châu Âu

| Sản phẩm | Tính năng đáng học | Phương án áp dụng |
|---|---|---|
| **ALLPLAN Civil/Bridge (Đức)** | Mô hình theo trục cầu, mặt cắt biến đổi bằng tham số; sinh hình chiếu và cắt ngang/dọc từ mô hình, có cả render phối cảnh. | Xây dựng mô hình hình học duy nhất với các mặt cắt theo trục và kết cấu, xuất 2D liên kết, hỗ trợ góc nhìn orthographic lẫn phối cảnh. [Mô hình tham số](https://www.allplan.com/workflows/bridge-workflow/model-creation-without-compromise/), [tạo bản vẽ](https://www.allplan.com/workflows/bridge-workflow/create-drawings/), [workflow cầu](https://www.allplan.com/workflows/precast-girder-bridge). |
| **SOFiSTiK Bridge + Infrastructure Modeler (Đức)** | Trục ngang/dọc, placement/cấu kiện, tham số mặt cắt thay đổi; sinh mặt bằng, mặt cắt và trắc dọc. Mặt cắt có thể tự cập nhật khi đổi trục; một loại hình cắt dọc triển khai cần lệnh cập nhật riêng. | Thiết kế explicit dependency và revision; "cũ/chưa cập nhật" phải hiện rõ, không để bản vẽ cũ cùng 3D mới. Phân biệt mặt cắt dọc triển khai theo trục cong, mặt phẳng dọc thẳng. [Workflow 2026](https://docs.sofistik.com/2026/en/bridge_modeler/introduction.html), [sections](https://docs.sofistik.com/2026/en/bridge_modeler/cmdref/shop_drawings/sections.html), [longitudinal section](https://docs.sofistik.com/2026/en/bridge_modeler/cmdref/shop_drawings/unfolded_section.html). |
| **Novapoint + Quadri (gốc Na Uy, hiện thuộc Trimble)** | Người dùng duyệt các mặt cắt được tính tại lý trình, bật lớp, chọn khoảng bước và điểm đổi hình học, đo ngang/đứng/nghiêng, snap, nhìn XYZ và thuộc tính. Mô hình 3D lấy đầu vào từ mặt cắt. | Mặt cắt thành công cụ làm việc tương tác chứ không phải ảnh chụp; trượt cọc, đo chính xác theo mô hình, kiểm so sánh trước–sau và hiện trạng. [Hướng dẫn mặt cắt](https://help.trimble.com/doc/novapoint/novapoint/road/road-design-task/design/cross-sections), [Novapoint](https://www.trimble.com/en/products/novapoint), [nguồn gốc sản phẩm](https://news.trimble.com/2015-09-02-Trimble-Acquires-Vianova-Systems-to-Expand-Its-Civil-Engineering-and-Infrastructure-Software). |
| **Tekla Structures (gốc Phần Lan, hiện thuộc Trimble)** | Bản vẽ liên kết với mô hình, kích thước/nhãn và view cập nhật theo thành phần. Hình chiếu nhiều hướng, mặt cắt, layout, khung tên, bảng vật liệu. | ID cấu kiện nối bảng thuộc tính, hình 2D, 3D và báo cáo. Tách nội dung kỹ thuật khỏi ghi chú do người dùng đặt; lại sinh kích thước khi đổi phiên bản. [Drawing guide](https://support.tekla.com/doc/tekla-structures/2025/dra_quick_start_to_ts_drawings), [Drawing views](https://support.tekla.com/doc/tekla-structures/2023/dra_views), [nhà sản xuất tại Phần Lan](https://www.tekla.com/uk/trademarks). |
| **Lumion (Hà Lan)** — trình bày | LiveSync với CAD/BIM, vật liệu PBR, ánh sáng môi trường, thư viện bối cảnh, ảnh/hoạt ảnh/panorama. | Học phong cách phối cảnh có quy mô con người và môi trường; ảnh trình bày từ cùng phiên bản kỹ thuật, giảm chi tiết trên máy yếu. Không mua license hoặc dùng asset thương mại trái phép. [Workflow](https://lumion.com/product/lumion-pro), [nhà cung cấp](https://lumion.com/legal/terms-of-service). |

**Chọn chuẩn tham chiếu:** HintCAD + Novapoint cho đường; Glodon + ALLPLAN + SOFiSTiK cho cầu; ZWCAD + Tekla cho cách thể hiện CAD; HintVR + Lumion cho phối cảnh. Điểm khác biệt giữ nguyên là *thẩm tra hình học, kết cấu và văn bản Việt Nam có truy xuất nguồn*. Không cố xây lại toàn bộ CAD/solver thương mại.

## 3. Không gian làm việc đề xuất (UI/UX)

```text
┌ Dự án ▸ phiên bản ▾ / hiện trạng–phương án ▾ / Lưu tầm nhìn / Xuất ────────────┐
│ [Bản vẽ 2D] [Mặt cắt] [3D kỹ thuật] [3D phối cảnh] [Bản đồ] [So sánh]       │
├──────────────────┬──────────────────────────────────┬───────────────────────┤
│ Cây mô hình      │ Bình đồ CAD | Trắc dọc           │ Chi tiết đối tượng   │
│ tuyến / nhánh    │                                  │ ID, lý trình, vật liệu│
│ cầu / nhịp / trụ │────────────┬─────────────────────│ nguồn, xác nhận       │
│ mố / nền / MEP   │ Mặt cắt A–A │ 3D cùng cấu kiện    │ lỗi, số đo, căn cứ    │
│ Lớp hiện trạng   │ thanh cọc   │ view cube / cắt khối│ hành động kiểm tra   │
├──────────────────┴────────────┴─────────────────────┴───────────────────────┤
│ Km … ▾  ← trước | trượt lý trình | sau →   ΔZ   mm/m    CRS / phiên bản     │
└──────────────────────────────────────────────────────────────────────────────┘
```

Desktop mặc định 2 vùng (bình đồ hoặc 3D rộng, inspector bên phải), cho phép 2/4 viewport, kéo divider, phóng toàn màn hình. 4 viewport là tùy chọn, không bắt buộc để tránh quá tải. Tablet dùng 2 vùng, mobile một vùng toàn màn hình + sheet trượt dưới; toolbar biểu tượng có tooltip, không ngắt chữ. Khi bấm lỗi, cùng ID cấu kiện/cọc được highlight ở mọi view tương thích; camera không giành quyền sau mỗi lần người dùng bật lớp. Có nút "Xem toàn công trình", "Về vị trí lỗi", "Đồng bộ/khóa view".

**Hệ phong cách (đề xuất riêng, không sao chép):** kỹ thuật nền trắng/ngà (in) hoặc than xanh đậm (làm việc), đường nét đen/ghi; hiện hữu xám, thiết kế xanh lam, đường tim xanh đứt/chấm theo style, phương án cam, lỗi đỏ, thiếu dữ liệu vàng kèm biểu tượng; không dùng màu là thông tin duy nhất. Mặt cắt nét biên đậm, nét thấy vừa, nét khuất đứt, đường trục, hatch vật liệu, kích thước/đơn vị rõ, bố trí nhãn tránh chồng. Phối cảnh có bảng vật liệu bê tông/nhựa/thép/kính và ánh sáng tự nhiên, không phủ nhãn lỗi dày đặc. Lớp kiểm tra bật riêng. Đối tượng chưa rõ chiều cao dùng footprint/nét đứt, tuyệt đối không tô khối giả giống nhà thật. Luôn hiện watermark "Hình học minh họa" nếu chứa giả định.

### 3.1. 2D kỹ thuật: vẽ thực sự, không phải Cesium 2D

- **Bình đồ:** tuyến thật trong hệ tọa độ dự án; tim và mép, cong tròn/clothoid, mốc cọc, nút giao, trụ/mố, ranh giới, mũi tên Bắc, thước tỷ lệ và lưới. Đo khoảng cách, offset từ tim, góc, diện tích; nhập tọa độ, snap đầu/giữa/giao điểm theo đối tượng hỗ trợ. Bản vẽ gốc giữ nguyên; lớp số hóa và mô hình dựng lại bật/tắt, có cảnh báo sai lệch. Phối cảnh 2D: tổng mặt bằng tô màu, bóng nhẹ chỉ để minh họa, cùng hình học.
- **Trắc dọc:** lý trình theo trục x, cao độ theo trục y; đường thiết kế và mặt đất có nguồn, lý trình điểm đổi dốc, bảng cao độ/slope/bán kính/chiều dài, vị trí công trình vượt. Tỷ lệ ngang/dọc độc lập được hiển thị; phóng đại đứng nếu có phải ghi rõ, không dùng kích thước pixel để đo. Trường cao độ thiếu không nối giả.
- **Mặt đứng:** trước/sau/trái/phải theo trục cục bộ công trình, cũng có hướng Bắc/Đông tùy dữ liệu CRS; nhìn theo trục/sườn, hình chiếu trực giao. Không nhầm mặt đứng hình chiếu với mặt cắt xuyên vật thể.
- **Mặt cắt:** A–A ngang vuông góc tim tại cọc, B–B dọc triển khai theo tuyến, mặt phẳng dọc theo 2 điểm, C–C xiên tùy góc, cắt ngang ở cao độ Z, cắt chính diện/sau/trái/phải/đáy, cắt qua trụ/mố/nhịp; ghi hướng nhìn, vị trí, tọa độ, mặt cắt tiếp diễn và độ sâu. Mặt cắt ngang đường hiển thị tim, mép, chiều rộng offset, dốc ngang/siêu cao nếu có, đất hiện hữu, taluy/rãnh nếu có số liệu. Cầu: bản mặt, dầm, trụ, mố, gối và phần móng chỉ khi có mô hình; nếu thiếu ghi "chưa mô hình hóa". Kéo thanh cọc và mặt phẳng cập nhật preview, dừng kéo gọi tính chính xác. Có thể lưu nhiều mặt cắt vào tờ. Tách cắt mở/cắt kín, hatching vùng kín, không tự vá đường biên hở để cho ra diện tích.
- **Bản vẽ CAD xuất:** modelspace giữ đơn vị thực, paperspace A0–A4 với khung tên, tỷ lệ từng viewport, ký hiệu mặt cắt, đường dẫn chi tiết, legend, danh sách tờ và revision. Xuất DXF có layer/entity và PDF vector/SVG. Kiểm mở lại bằng trình đọc độc lập, không chỉ screenshot. DWG giữ #62, không phát sinh chuyển đổi trái phép. Trước mắt khung tên "bản vẽ kiểm tra/đề xuất sơ bộ"; chưa gắn chữ ký phê duyệt, chưa coi là bản vẽ thi công.
- **Chỉnh tham số:** thay nhịp, cọc, mặt cắt mẫu, cao độ, bề rộng,… qua form kèm hình giải thích; preview, undo/redo, lưu phiên bản mới rõ ràng và chạy kiểm lại. Không sửa trực tiếp bản vẽ gốc, không sửa trị số tiêu chuẩn, không ghi đè kết quả.

### 3.2. 3D kỹ thuật

- Trình xem cục bộ của công trình: nền sạch và hệ trục X/Y/Z; cube 6 hướng, isometric, orthographic, phối cảnh đổi camera; zoom fit bounds kể cả cầu dẫn và cấu kiện nhô ra, orbit/pan/zoom và chọn tâm xoay. View được lưu theo revision.
- Các style: wireframe (nét cạnh đặc trưng, không lộ mật độ tam giác tessellation mặc định); hidden-line/shaded-with-edges; solid phân lớp vật liệu/cấu kiện; transparent/x-ray; isolate/hide/show; explode minh họa ghi khoảng dịch chuyển, không phục vụ đo. Kiểu nét CAD dùng đúng đường biên hình học, không nhờ LLM vẽ nét.
- Clipping box 6 mặt, mặt phẳng cắt trượt/xoay theo cọc hoặc tọa độ, đảo hướng, cap/hatch nếu đã tính hình cắt đúng; bên cạnh mở 2D vector của cùng mặt cắt. Đo chiều dài/độ cao/khoảng cách và bắt điểm từ đối tượng hình học, không đo từ ảnh post-process hay mesh LOD thấp.
- Cây cấu kiện: chọn tim tuyến/nhánh, nhịp, bản mặt, loại dầm, trụ, mố, cầu dẫn, gối/lan can/móng nếu tồn tại; inspector hiện mã ID, số đo, material, nguồn, trạng thái thiếu dữ kiện và lỗi. Từ bảng giao cắt click vào mô hình; cho phép nhìn vùng tĩnh không và khoảng hở đã đo (không tự đặt yêu cầu).

### 3.3. 3D phối cảnh và công trình hoàn thiện

- Chuyển ngay từ model kỹ thuật sang cảnh có vật liệu vật lý PBR (nhựa đường, bê tông, thép), mặt đường/vạch sơn/lan can được dựng từ thông số có nguồn, ánh sáng thời điểm/ngày, bóng, bầu trời, màu môi trường ổn định. Bổ sung textured assets có giấy phép hoặc tự dựng thủ tục; ưu tiên hiệu ứng giúp hiểu thiết kế thay vì chỉ đẹp. Nhà hiện hữu lấy dấu vết OSM có nguồn; nhà không rõ chiều cao chỉ hiện dấu vết hoặc layer minh họa riêng. Không tạo hồ sơ 3D photorealistic giả rồi gắn "hiện trạng thật".
- Góc quan sát: bird's-eye toàn nút, góc chéo nhìn thân cầu/trụ, đường phố dưới cầu, góc người lái theo tim, trước/sau. Camera path theo tuyến hoặc keyframe, ghi cao độ/cọc/góc nhìn. So sánh cùng camera và ánh sáng, bật lớp hiện hữu hoặc phương án. Xuất PNG, ảnh vector cho 2D; video/ảnh 360 là giai đoạn sau.
- Xe chuyển động và cây cảnh là **minh họa**, không phải kết quả mô phỏng. Khi kết nối mô-phỏng có số đo, gắn scenario/seed/thời kỳ đầu vào và báo chỉ số riêng; không dùng traffic demo để khẳng định cải thiện thực tế. Mô phỏng 4D thi công chỉ sau khi có WBS/activity, liên kết ID cấu kiện, thời lượng và phụ thuộc tiến độ đã xác nhận; không tự phát minh lịch thi công.

## 4. Thiết kế kỹ thuật: một nguồn mô hình, nhiều biểu diễn

```text
File gốc bất biến + manifest/nguồn → Parser/đối chiếu/người xác nhận
       ↓
InfraModel/RoadModel phiên bản hóa (trục, mặt cắt, tham số, vật liệu, nguồn)
       ↓   hình học xác định, mã cấu kiện ổn định, ma trận đặt/CRS
       ├─ geometry exact / profile / section / elevation → primitives 2D → SVG/DXF/PDF
       ├─ tessellation + edge data + picking map → GLB (CAD 3D) / LOD hiển thị
       ├─ cùng GLB và vật liệu + hiện trạng có giấy phép → Cesium cảnh hoàn thiện
       └─ rule/solver hiện có → findings (ID, cọc, vị trí, nguồn, trạng thái) → mọi view
```

**Hợp đồng đề xuất cần CCR, chưa triển khai:** 
- `ViewSpec`: project ID, model revision/hash, view type (plan/profile/elevation/section/technical/render), alignment ID, station hoặc origin/direction/up, mặt phẳng normal/offset, depth/thickness, tỷ lệ, hệ trục, visibility, style, camera. `view_id` có thể do người dùng lưu, không xác nhận được thông số thiết kế. Cắt theo trục cong dùng nhiều mẫu lý trình và định nghĩa phép triển khai; mặt phẳng xiên dùng hệ cục bộ.
- `GeometryViewResult`: revision/hash, CRS, đơn vị, frame transform và sai số/tolerance; primitives (line/arc/polyline/path/hatch/text/dimension; thuộc tính visible/hidden/cut), component/element ID, nguồn và trạng thái; nếu đường biên hở/thiếu dữ liệu trả warning không đo được thay vì tự khép.
- `ComponentManifest`: ID ổn định theo revision, parent, loại, placement matrix, bbox, material (chưa biết nếu thiếu), provenance, mesh feature mapping và LOD. Model hash + view spec + phiên bản thuật toán/style là cache key. Tách ảnh render, tài sản trang trí khỏi geometry kiểm tra.
- Model nguồn dùng float64 và hệ tọa độ dự án VN-2000 được xác định (mét, điểm gốc, trục, mốc cao độ); GPU dùng gốc cục bộ để tránh jitter ở tọa độ lớn. Chuyển WGS84/ECEF chỉ cho địa lý; có test kiểm thứ tự trục/góc quay/datum. Ghi phiên bản mô hình và mối quan hệ giữa ID trước/sau; không giả định ID ổn định nếu cấu kiện bị xóa. Không suy ra chiều cao/mặt cắt từ hình ảnh AI. IFC 4.3 là định dạng trao đổi, không phải renderer hay giấy phép TCVN ([IfcAlignment](https://standards.buildingsmart.org/IFC/RELEASE/IFC4_3/HTML/lexical/IfcAlignment.htm)).
- API ý tưởng: list views / create view job / GET view result / export drawing sheet; schema cụ thể do Duet/Claude ký CCR theo quy trình. Preview cắt nhanh dùng mesh chỉ để quan sát, cắt chính xác và xuất tính bằng profile analytically cho đường, giao mặt phẳng với solid/biên mô hình cho cầu. Nếu chỉ có mesh, ghi sai số tessellation/approx và vô hiệu đo chính xác nếu không đủ. Ẩn nét và giao cắt vật thể cần thuật toán xác định; không lấy pixel screenshot làm kích thước.

### Lựa chọn công nghệ

| Phần | Chọn cho bước đầu | Lý do / điều kiện |
|---|---|---|
| Mô hình và tác vụ | Giữ FastAPI, Pydantic, worker hiện có, InfraModel/RoadModel và Python geometry | Không đập lại toàn repo; tạo module projection/section của Duet qua CCR; sinh kết quả theo phiên bản; cache đọc. |
| CAD 2D | React + SVG cho view vector vừa, Canvas/WebGL khi benchmark cảnh lớn chứng minh cần; dùng HTML inspector độc lập | SVG dễ in, kiểm DOM và đo; backend cung cấp primitives, style nhất quán. Khi chuyển Canvas vẫn giữ ID, phép biến đổi, snap và xuất từ cùng primitives. Không dùng bitmap nền 2D Cesium làm bản vẽ. |
| In/xuất | `ezdxf` đang có cho DXF; SVG/PDF vector cùng dữ liệu; giấy và tỷ lệ độc lập | DXF model/paperspace và viewport có tài liệu chính thức: [paperspace](https://ezdxf.readthedocs.io/en/stable/concepts/paperspace.html), [drawing/export](https://ezdxf.readthedocs.io/en/stable/addons/drawing.html). Font Unicode kiểm license và kiểm mở lại. |
| 3D kỹ thuật | Thử trước trong Cesium/Resium hiện có với local frame, camera orthographic, clipping, mesh edge/pick mapping. Nếu chức năng/hiệu năng CAD bị giới hạn, so một prototype Three.js/R3F cục bộ dùng cùng GLB. | Giữ một renderer ban đầu, chỉ thêm renderer nếu đo và review chứng minh cần; tuyệt đối không tạo hai pipeline hình học. Tài liệu [Cesium Model](https://cesium.com/learn/cesiumjs/ref-doc/Model.html), [clipping](https://cesium.com/learn/cesiumjs/ref-doc/ClippingPlaneCollection.html), [Three.js OrthographicCamera](https://threejs.org/docs/pages/OrthographicCamera.html), [GLTFLoader](https://threejs.org/docs/pages/GLTFLoader.html). Xác minh API của phiên bản pin trước khi code; không dựa tính năng mới chưa khóa. |
| 3D bản đồ/phối cảnh | Giữ Cesium, GLB, vật liệu PBR, tile/LOD khi có dữ liệu hợp pháp; giới hạn shadow và độ phân giải theo GPU | Mô hình địa lý đã hoạt động; tài liệu [explicit/request rendering](https://cesium.com/blog/2018/01/24/cesium-scene-rendering-performance/) giải thích render khi thay đổi. Dùng `requestRenderMode` sau test tất cả sự kiện tile/clip/camera/model/layer, animation thì cần render liên tục có kiểm soát. |
| Kết cấu/geometry kernel | Duet đánh giá phần hỗ trợ chính xác và giấy phép của engine sẵn có, có thể spike IfcOpenShell/công cụ hình học khác lúc cần | Không thêm kernel CAD nặng chỉ để có màu đẹp. Chưa chọn dependency mới hoặc triển khai giải thuật kết cấu. Lập benchmark/giấy phép/lockfile trước khi bổ sung. |

### Hiệu suất và trải nghiệm (mục tiêu sản phẩm, KHÔNG phải ngưỡng tiêu chuẩn)

- Scene tối ưu: tải theo vùng/lý trình, instancing cho trụ/lan can giống nhau, BVH cho truy vấn, LOD GLB cho render, hình học gốc cho đo. Giải phóng texture/object URL/worker cũ khi đổi project; tránh hai API call do effect lặp; hủy job/preview cũ, debounce mặt phẳng cắt. Tách caption/vector annotation khỏi renderer; gom marker, hiển thị nhãn chi tiết theo zoom, không che mô hình. Không chạy Cesium + renderer khác cùng lúc trên mobile nếu không cần. Offline dữ liệu demo; graceful fallback về 2D khi WebGL lỗi.
- Ghi baseline ở desktop có GPU (ví dụ 16 GB RAM, GPU 4 GB VRAM) và Android tầm trung có WebGL2; ghi trình duyệt/GPU/độ phân giải/test dataset, đo riêng không chạy các test nặng đồng thời. 3 bộ cảnh: XML 1 tuyến, cầu mẫu + hn01, mô hình tổng hợp lớn với số cấu kiện/triangle được ghi; 3 lần cold và 5 lần warm. Đo thời gian đến usable, time-to-first-GLB, p50/p95 frame interval khi xoay, idle render events, heap/GPU proxy, request count, export latency và crash.
- Mục tiêu ban đầu sau tối ưu: view 2D dùng được dưới 2 giây với mẫu local cache, mẫu cầu 3D dưới 5 giây warm trên desktop mục tiêu; p95 frame interval ≤ 33 ms khi tương tác desktop mẫu và ≤ 50 ms mobile mẫu nếu GPU hỗ trợ; cảnh đứng yên giảm ≥70% frame render so với baseline trên cùng máy. Đây là target UX đề xuất, có thể điều chỉnh sau benchmark, không hứa chạy trên mọi máy. Khi cảnh lớn, progressive load và lộ trình/chỉ báo tải; không treo trang. Không dùng phép đo RAF phần mềm của QA 23/12 làm số chuẩn.

## 5. Backlog/roadmap có nghiệm thu

Ước lượng **6–8 tuần** để có workstation 2D/3D và phối cảnh MVP chất lượng nội bộ nếu dữ liệu và reviewer sẵn sàng, không phải cam kết thời gian chạy agent. Tờ bản vẽ thi công, reinforcement chi tiết, BIM kết cấu đầy đủ, 4D và GPU cảnh đô thị quy mô lớn thuộc giai đoạn tiếp theo. Làm theo gate thay vì đếm ngày; ưu tiên chức năng kỹ thuật trước mỹ thuật. Giữ CI và review chéo; mỗi mã là một issue/PR riêng, tách theo sở hữu.

| Mã / thời gian dự kiến | Làn | Đầu ra & phụ thuộc | Nghiệm thu |
|---|---|---|---|
| **VIS-00** · 2–3 ngày | Dot + Claude/Duet | Audit #92, wireframe UI, fixture và ảnh tham chiếu, benchmark 3 mức, đề xuất hợp đồng (CCR nếu thay schema/API) | Baseline tái lập được; quyết định tiêu chí và phân chia file; không thay luật. |
| **VIS-01** · tuần 1 | Dot | Layout workstation, inspector/layer tree, selection store, bố cục responsive và toolbar; dùng Fake nếu API chưa có | 390/768/1440 px, không overflow, không mất cảnh báo; cùng ID/cọc giữa view; còn 13 luồng E2E cũ. |
| **VIS-02A** · tuần 1–2 | Claude/Duet | Sinh view plan/profile, projection API và đơn vị/tọa độ, source mapping | Đối chiếu nguyên thủy XML/DXF và fixture thẳng/cong/clothoid, thiếu dữ liệu bị báo; bản vẽ và mô hình cùng hash. |
| **VIS-02B** · tuần 2 | Dot/Codex theo làn UI | CAD 2D: bình đồ, trắc dọc, mặt đứng, snap/đo/nhãn; xem gốc và dựng lại | Hiển thị đúng tỷ lệ, dimension từ geometry; chọn lỗi định vị, 2D còn dùng khi WebGL không có. |
| **VIS-03A** · tuần 2–3 | Claude/Duet | Engine mặt cắt theo cọc, dọc triển khai, mặt phẳng xiên/Z, vector đường biên, cap/hatch, bbox/depth, cache worker | Đường+cầu fixture thẳng/cong/xiên có đáp án độc lập; cắt không giao, biên hở, thiếu cao độ không giả khép. |
| **VIS-03B** · tuần 3 | Dot | UI mặt cắt: 6 hướng, 2 điểm, lý trình step, section slider, lưu A–A/B–B; sync 3D clipping | Kéo preview trơn; vector chính xác sau dừng; đổi revision vô hiệu kết quả cũ; lưu/mở lại view. |
| **VIS-04A** · tuần 3–4 | Claude/Duet | Bộ tham số cầu/đường và mapping ID, geometry/mesh style, vật liệu/feature IDs; cập nhật theo revision và exports | Fixture 5 nhịp, trụ 4, mố 2, mặt cắt dọc/ngang cùng shape; không tạo chi tiết không có input. |
| **VIS-04B** · tuần 4 | Dot | 3D kỹ thuật wire/edge/solid/x-ray, orthographic, clipping box và full bounds camera, pick & isolate | Cầu không cắt khung mặc định; 6 hướng đúng, component click liên kết inspector + 2D, đo từ nguồn đúng. |
| **VIS-05A** · tuần 4–5 | Claude/Duet | Xuất DXF sheets/PDF vector (layer, viewport, dim, scale metadata, revision); tái sinh từ cùng view/result | Đọc lại DXF và PDF độc lập; khung tên, đơn vị, tỷ lệ rõ; tờ cũ được gắn stale sau đổi model. |
| **VIS-05B** · tuần 5 | Dot | Sheet manager/preview, tải từng tờ/bộ, bản in PDF, layout Việt hóa | Bộ bình đồ, trắc dọc, A–A, B–B, mặt đứng, chi tiết trụ; không ghi "thi công" khi chưa duyệt. |
| **VIS-06** · tuần 5–6 | Dot (dữ liệu/UI), Claude/Duet (semantics theo hợp đồng) | 3D phối cảnh: PBR, texture có phép, lighting, context, camera path, so trước–sau, ảnh | Cùng model revision với CAD, không sửa tọa độ để đẹp, nhãn giả định và attribution; ảnh 2–3 góc trước/sau. |
| **VIS-07** · tuần 6–8 | Dot + Codex (QA độc lập) / Claude/Duet (fix lõi) | Performance, visual regression, end-to-end thật/giả, kiểm 2D–3D–DXF–IFC đồng nhất, bàn giao | 13 luồng cũ + test mới đạt, CI xanh, benchmark so baseline, review chéo và người duyệt trước khi merge. |

Song song: Dot tiếp tục thu thập tài liệu về kết cấu, vật liệu, thi công và pháp luật có quyền sử dụng; Codex chuẩn hóa và kiểm nguồn theo #85/#22, không nạp chung kho nếu chưa duyệt. Người làm test đáp án độc lập với người viết thuật toán. QA và baseline #92 bắt đầu được ngay, không chờ CCR; geometry contract và luật do Claude/Duet làm sau duyệt. Không sửa chung file với Claude/Duet, không tự merge, không mở tài khoản/chi phí hoặc triển khai thật. Với dữ liệu thiếu, tiếp tục bằng Fake có nhãn.

## 6. Kịch bản chuẩn: cầu vượt giả định Ngã Tư Sở

1. Mở phiên bản cầu mẫu và gói hiện trạng hn01 có manifest. Cả 2D/3D mở đúng phạm vi; đất nền giả định ghi rõ, OSM là tham khảo không phải khảo sát.
2. Hiện bình đồ có tim, mép, hướng Bắc và nhịp; click cọc, trắc dọc nhảy tới vị trí. Chọn mặt cắt A–A tại giữa nhịp, B–B qua trụ, C–C xiên theo 2 điểm và mặt đứng bên trái/phải. Mỗi view hiển thị đơn vị, ID, nguồn, tỷ lệ. Đối chiếu kích thước với fixture độc lập, tiêu chí geometry sai số ≤1 cm cho mô hình tham số đơn giản vốn đã có trong kế hoạch S2-01 (không phải ngưỡng luật); sai số render/mesh riêng.
3. Trên 3D kỹ thuật, chọn trụ → cây cấu kiện + hình cắt highlight; cắt box qua cầu và mặt cắt vector xuất đúng đường biên. Khi thiếu kích thước hoặc cao độ, thông báo tham số thiếu và không kết luận. Đo chênh cao từ geometry gốc, không nhìn pixel. Chuyển phối cảnh, same revision/ID tương ứng.
4. Sửa tham số một nhịp hoặc chiều rộng theo fixture, tạo revision mới. Bình đồ, trắc dọc, mặt cắt, mô hình, export và kết quả kiểm chạy lại đồng bộ; bản cũ vẫn mở, kết quả cũ gắn revision cũ. Không auto-approve.
5. Chụp view trên cao, nhìn cạnh cầu, góc phố dưới cầu và so trước–sau với cùng camera; trên bản CAD không có cây/xe trang trí gây che chi tiết. Xuất DXF/PDF, mở độc lập để kiểm kích thước, layout, font. 
6. Rà lại kết quả giao cắt: 3 ca tổng hợp giao/không giao/thiếu dữ liệu không đổi; hn01 chỉ là hình học minh họa. Phân biệt khoảng hở yêu cầu do người nhập/nguồn với căn cứ đã được duyệt. 3D đẹp không có nghĩa đạt chuẩn.

### Thước đo nghiệm thu tổng thể
- **Tính khoa học:** 100% primitive đo được truy ngược ID/revision/nguồn; mọi giá trị thiếu có nhãn, không hiển thị 0 thay thiếu. So kích thước 2D–3D–DXF–IFC theo bộ đáp án và tolerances đề xuất; local/world transform qua bài test độc lập.
- **Tính tiện dụng:** 3 kỹ sư thử nhiệm vụ tìm cọc, xem 3 mặt cắt, chọn cấu kiện và xuất tờ; đo tỷ lệ hoàn tất, thời gian, số thao tác và lỗi hiểu sai. Target ≥90% nhiệm vụ hoàn tất không cần hướng dẫn sâu; mẫu nhỏ chỉ để thử nghiệm usability, không khẳng định hiệu quả dân số.
- **Tính đẹp:** ít nhất 3 bộ ảnh cùng camera và layer, không cắt thân cầu/trụ trong fit-all, không nhãn chồng vùng quan trọng, style lineweight rõ khi in, text tiếng Việt đọc được; desktop/tablet/mobile kiểm chiều ngang, keyboard và tương phản. 
- **Tính an toàn:** mọi query pháp lý và kết luận giữ năm trạng thái; tách engineering visualization, analysis và legal evidence; không tiêu chuẩn nước ngoài làm mặc định Việt Nam; không đổi verified_by/approved_by. Hồ sơ mật chạy local, không gửi dịch vụ ngoài. Dùng model synthetic và nguồn được phép; baseline 847 pytest/5 CI job của main hiện tại không bị làm yếu; số test phải tăng khi thêm tính năng.

## 7. Quyết định đề nghị

1. Ưu tiên **CAD 2D + mặt cắt chính xác + 3D kỹ thuật đồng bộ** trước; phối cảnh cải thiện song song bằng style/asset hợp pháp, không hi sinh hình học.
2. Giữ stack hiện có, không mua phần mềm và không thêm renderer/kernel nặng tới khi có kết quả spike và giấy phép.
3. Chọn Ngã Tư Sở làm showcase MVP, có một mô hình giản đơn kiểm được bằng đáp án độc lập. Nhà, hầm và dự án phức tạp mở rộng sau khi hoàn thành test đường/cầu.
4. Chủ dự án duyệt đề xuất và phân chia backlog; sau đó Dot làm VIS-01/#92, Claude/Duet đề xuất CCR cho view/geometry; Codex độc lập giúp code/QA theo làn được giao. Các nghiên cứu ngoài không được coi là luật hay quyền sử dụng asset.

**Không trong phạm vi:** kết luận chịu lực bằng mắt, xây dựng toàn bộ phần mềm CAD đa ngành, tự tạo bản vẽ thi công đã duyệt, mô phỏng giao thông đã hiệu chỉnh khi chưa có số liệu, photorealistic bản đồ thương mại chưa được phép dùng.
