# Kế hoạch hoàn thiện Duyệt Đường Drawing

Ngày lập 15/12/2026 · [Khôi phục trên máy khác](BAN_GIAO_2026-12-15.md) · [Tiến độ](STATUS.md) · [Nhiệm vụ Anti](ANTI.md)

## Đích bàn giao

Kỹ sư mở lại một dự án, chọn đúng phiên bản hồ sơ và bộ tiêu chí, kiểm tra tuyến, xem từng phát hiện trên bản đồ hoặc bản vẽ, đối chiếu số đo với căn cứ rồi xuất báo cáo có thể tái lập. Bản đầu ưu tiên bình đồ, trắc dọc, mặt cắt ngang và cảnh báo địa lý. Hồ sơ thiếu dữ kiện phải hiển thị rõ phần chưa thể đánh giá. Người có chuyên môn chịu trách nhiệm kết luận.

Mốc gần nhất là bản thử nội bộ có truy xuất nguồn cho LandXML và DXF bình đồ. Không để việc thiếu IFC, PDF hoặc bản đồ trực tuyến cản trở mốc này. Chỉ mở thử nghiệm hồ sơ thật sau khi đạt M0–M4 và M8 cho phạm vi đã chọn. Các con số về khối lượng, thời gian và mẫu dưới đây là mục tiêu đề xuất, cần điều chỉnh sau khi đo trên máy mới.

## Hiện trạng và quyết định ưu tiên

| Thành phần | Bằng chứng trong bản chuyển máy | Khoảng trống cần xử lý |
|---|---|---|
| Hình học | backend/app/drawing/models.py, geometry, parsers, checks | DXF chỉ có bình đồ TIM_TUYEN, nhận dạng đường chuyển tiếp gần đúng |
| Kết quả | pipeline.py, router.py, report.py, corridor, geo | Cần lưu chính xác bộ luật đã chạy và truy lại từng lần xử lý |
| Luật | rules/cao_toc_v1.yaml, rules.py | pipeline.py đang cho phép luật chưa xác minh. Còn 6 nhóm mâu thuẫn |
| Bản đồ | frontend/src/drawing, Cesium, lớp OSM, DEM mẫu | Khung bao CRS thô, thiếu ranh giới đúng thời điểm, phụ thuộc nền mạng |
| Kho dữ liệu | archive.py và data/drawing/anti | verify kiểm tra đường dẫn, mã băm, cộng số dòng khai báo. Chưa tự chứng minh nội dung đúng |
| Kiểm thử | 134 ca Drawing đạt với uvloop tại máy nguồn. STATUS.md lưu E2E lịch sử | Phải chạy lại trên máy đích. Ảnh cũ không chứng minh phiên mới đạt |
| Điều phối | AGENTS.md và run-anti.sh | Anti chưa chạy được tại máy nguồn. Không có tiến trình nền tự thu thập |

**Thứ tự phụ thuộc** M0 → M1 → M2 → M3 → M4 → M8. Anti bắt đầu A1 ngay khi có môi trường. M5 và M6 có thể phát triển sau M2 với mẫu độc lập. M7 chỉ bắt đầu khi có IFC định vị và thư viện phù hợp. M8 áp dụng lại cho từng định dạng mới. Không dùng thời gian chờ xác minh luật để tự suy diễn ngưỡng.

## Tổ chức công việc

| Mốc | Công sức Codex dự kiến | Đầu ra dùng để nghiệm thu |
|---|---:|---|
| M0 Khôi phục | 0,5–1 ngày | Biên bản máy đích và chạy mẫu |
| M1 Kho dữ liệu | 2–4 ngày | Lô có thể kiểm tra và báo cáo lỗi từng dòng |
| M2 Luật và phạm vi | 3–5 ngày | Chế độ demo, kiểm tra đã duyệt và bảng độ phủ |
| M3 Hồ sơ và lịch sử | 4–6 ngày | Mở lại dự án, xem phiên bản, chạy lại không ghi đè |
| M4 Bản đồ và báo cáo | 3–5 ngày | Truy ngược từ Excel về vị trí và nguồn |
| M5 DXF và địa lý | 4–8 ngày | Đọc thêm cấu hình lớp, kiểm định tọa độ |
| M6 PDF T11 | 4–7 ngày | Trích dữ kiện có liên kết vùng trang |
| M7 IFC T12 | 4–8 ngày | Hiển thị IFC có kiểm tra định vị |
| M8 Thử nghiệm và phát hành | 3–5 ngày | Hồ sơ kiểm thử, khôi phục, giới hạn sử dụng |

Tổng 27,5–49 ngày công nếu làm tuần tự, chưa tính chờ tài liệu, giấy phép, chuyên gia hoặc sửa lỗi sau thử nghiệm. Đánh giá lại sau M1 và sau hai bộ hồ sơ độc lập đầu tiên. Ưu tiên độ tin cậy và khả năng tái lập trước khi tăng số định dạng.

### M0 • Chốt trạng thái trên máy mới

1. Làm theo BAN_GIAO_2026-12-15.md. Ghi ngày, nền tảng, phiên bản Python, Node, SHA của ZIP, kết quả kiểm tra tệp và trạng thái Git nếu có. Không chép đè thư mục đang phát triển.
2. Kiểm tra manifest, đối chiếu 520 đường, 78 thủy hệ, 25 khu dân cư, 57 dòng nghiên cứu và 6 mâu thuẫn. Không cộng 686 thành số hồ sơ độc lập.
3. Chạy toàn bộ pytest, lint, build và E2E XML/DXF. Kiểm tra đăng nhập, tạo dự án, upload, job, chọn lỗi, 3D và Excel. Lưu ảnh, log đã bỏ bí mật, số ca đạt và lỗi môi trường vào STATUS.md.
4. Chạy tuyen_sach.xml, xác nhận không có lỗi gài. Tách riêng cảnh báo địa lý và thiếu dữ liệu. So từng mã, lý trình, đơn vị với expected_violations.json cho tuyến mẫu, tránh chỉ so tổng.
5. Nếu UI không mở được, kiểm tra lần lượt API 8000, worker cùng DB, proxy Vite 5173 và WebGL. Nếu chưa chạy được E2E, tiếp tục M1 bằng dữ liệu cục bộ và giữ M0 ở trạng thái chờ.

### M1 • Kho dữ liệu hai lớp và nghiệm thu lô

**Việc code đầu tiên** trong backend/tests/test_drawing_archive.py là thêm ca thay số records nhưng không thay nội dung. Hiện verify sẽ cộng sai. Sau khi tái hiện, sửa archive.py, tách bộ kiểm tra JSONL và trình tạo báo cáo khi cần. Giữ khả năng đọc lô demo hiện có.

1. Giữ raw/<batch>/ bất biến theo quy trình. Bản nhận có thể là tệp trích xuất, tài liệu tổng hợp hoặc tài liệu gốc. Ghi source_kind tương ứng. Chỉ gắn nhãn bản chính thức khi có bằng chứng. Lô mới có mã ngày, nguồn, số thứ tự. Khi chuẩn hóa lại, tạo phiên bản mới tham chiếu SHA cũ.
2. Mở rộng manifest hiện tại theo phiên bản. Bổ sung mã nguồn ổn định, ngày thu nhận có múi giờ, ngày dữ liệu nếu biết, địa bàn, phiên bản chuyển đổi, giấy phép và phạm vi sử dụng. Phân biệt ngày nhập kho với ngày nguồn công bố. Giữ thông tin tác giả và điều kiện chia sẻ khi xuất.
3. Với JSONL, đọc tuần tự, đếm bản ghi thực, phát hiện JSON hỏng, định danh trùng, nguồn thiếu, chỉ số ngoài miền, dữ liệu không hữu hạn. Đối chiếu dòng nguồn thay vì chỉ so SHA. Kiểm tra số trang PDF, chỉ số GeoJSON từ 0 và dòng Markdown từ 1 theo loại. Định dạng chưa hỗ trợ phải ghi rõ chưa kiểm được.
4. Kiểm tra mọi đường dẫn nằm trong lô, từ chối liên kết ra ngoài, tệp mồ côi, lô ghi dở. Phân biệt trùng byte với trùng thực thể qua các phiên bản. Không xóa nguồn. Lưu báo cáo lỗi riêng có file, dòng, mã lỗi, mô tả và hành động.
5. Đề xuất trạng thái received → normalized → needs_review → accepted hoặc rejected. Chỉ Codex nghiệm thu kỹ thuật. Dữ liệu chứa ngưỡng cần thêm phê duyệt chuyên môn tại M2. Ghi người thực hiện, thời gian, lý do và SHA vào nhật ký.
6. Xuất lại Excel theo lô có danh mục nguồn, số dòng khai báo và thực tế, dòng thiếu, trùng, chưa xác minh, liên kết tương đối. Giữ giá trị gốc trong JSONL, ghi chuỗi giống công thức thành văn bản an toàn trong Excel.

**Điều kiện đạt** lô hiện có vẫn kiểm tra được, mọi ca thay byte, sai số lượng, sai nguồn, lỗi JSON, path ngoài lô, trùng khóa và lô dở đều bị phát hiện. Chạy lại không sửa raw. Kiểm thử bằng thư mục tạm.

### M2 • Phân biệt kết quả minh họa và căn cứ đã duyệt

- Đọc rules.py, checks, pipeline.py và report.py. Tách tham số chế độ khỏi hai chỗ allow_unverified=True. Truyền chế độ từ dự án đến job, kết quả, API, giao diện và Excel. Lưu chế độ thực đã dùng ở thời điểm chạy.
- Demo tiếp tục hiện kết quả 8/3 có nhãn chưa xác minh. Chế độ đã duyệt chỉ tính tiêu chí đủ căn cứ. Ghi danh sách tiêu chí bị loại cùng lý do. Khi không còn tiêu chí phù hợp, trả trạng thái không đủ căn cứ. Không hiển thị kết luận đạt toàn tuyến khi thiếu đầu vào.
- Mỗi luật lưu phiên bản, điều kiện áp dụng, nguồn gốc, bảng, dòng, đơn vị, người và thời điểm duyệt, dấu băm nội dung đã phê duyệt. Khi giá trị hoặc điều kiện thay đổi phải duyệt lại. Dùng dữ liệu hiệu lực của module validity khi có liên kết. Thiếu chứng cứ hiệu lực thì chờ xác minh.
- Lập sáu phiếu riêng cho dốc xuống, bán kính cong đứng lõm cấp 120, bán kính cong nằm, bán kính đứng thông thường, làn dừng khẩn cấp và taluy. So sánh tài liệu, cấp đường, tốc độ, địa hình, trường hợp áp dụng, đơn vị, trang và bảng. Không chọn theo đa số nguồn thứ cấp.
- Viết kiểm thử ngay dưới, bằng, ngay trên mỗi ngưỡng có căn cứ. Kiểm tra đổi đơn vị, thiếu trắc dọc, đổi phiên bản, luật bị thu hồi và báo cáo tải lại sau khi file YAML đổi.

**Điều kiện đạt** không có kết luận đã xác minh dựa trên nguồn chưa duyệt. Một luật không áp dụng, thiếu dữ liệu, lỗi xử lý và đạt là bốn tình huống phân biệt được trong UI và Excel.

### M3 • Quản lý dự án và phiên bản

1. Rà soát project.json, thư mục theo lần tải lên và hàng đợi hiện hành. Bổ sung chỉ mục SQLAlchemy cho dự án, phiên bản đầu vào, lần chạy và tệp kết quả. Mỗi bản ghi có ID, chủ sở hữu hoặc phạm vi truy cập, thời gian, khóa lưu trữ và SHA. Không lưu lại tệp nhị phân lớn trong DB.
2. Viết bước nhập chỉ mục dự án cũ có chế độ xem trước. Sao lưu trước chuyển đổi. Gặp dự án chưa xác định chủ thì chờ phân quyền. Đảm bảo chạy lại không tạo bản sao. Kiểm thử với SQLite và kiểm tra tương thích Postgres.
3. Đề xuất GET /drawing/projects có phân trang, danh sách phiên bản và lịch sử chạy theo dự án. Giữ các đường dẫn cũ. Thử quyền xem, ghi và truy cập chéo dự án cho model, layer, GLB, báo cáo và job.
4. Lưu bản chụp tham số lần chạy gồm file, CRS, cấu hình tuyến, phiên bản bộ đọc, luật, DEM, lớp GIS, thời điểm và cảnh báo. Khóa kết quả theo run_id. Job cũ kết thúc sau không được thay phiên bản đang xem.
5. Bổ sung mục Gần đây trong DrawingPage.tsx, mở lại sau tải trang, hiển thị chờ, đang chạy, lỗi, thử lại. Cho so sánh hai lần theo mã luật, tuyến, lý trình và sai số được ghi rõ. Hiện riêng kết quả đổi do thay luật hoặc thay hồ sơ.

**Điều kiện đạt** tải A rồi B, cho A xong sau B, mở lại trình duyệt vẫn thấy B và có thể xem A. Tải Excel từng lần phải khớp mô hình, số liệu và bộ luật tương ứng.

### M4 • Tra cứu và báo cáo kỹ sư

- Đồng bộ lựa chọn giữa ViolationPanel.tsx và MapViewer.tsx. Lọc theo nhóm, mức độ, lý trình, trạng thái căn cứ. Khi bỏ lọc phải khôi phục toàn bộ. Chọn bằng bàn phím, đọc được ở màn hình nhỏ và không dựa duy nhất vào màu.
- Phiếu phát hiện gồm số đo, yêu cầu, đơn vị, chênh lệch, đoạn tuyến, nguồn đầu vào, vị trí nguồn, lý do, mức tin cậy và nhãn cần kiểm tra. Giữ độ chính xác gốc khi tính và chỉ làm tròn khi hiển thị.
- Excel gồm tổng quan, phát hiện, phần chưa kiểm, nguồn và phiên bản. Đưa ID lần chạy và ID phát hiện lên từng dòng chi tiết. Phân biệt báo cáo lọc với báo cáo đầy đủ. Thử tên tiếng Việt, chuỗi dài, trường trống và dữ liệu giống công thức.
- Khi thiếu WebGL hoặc nền mạng, bảng lỗi và xuất báo cáo vẫn dùng được. Ghi rõ trạng thái lớp nền và mô hình 3D.

**Điều kiện đạt** chọn ba dòng đại diện, đối chiếu UI, API, Excel và nguồn. Số đo, đơn vị, lý trình, mã luật, trạng thái và số lượng phải thống nhất. Thử thêm trường hợp không có phát hiện.

### M5 • DXF và dữ liệu địa lý

1. Anti cung cấp cấu hình lớp và bản đối chiếu thủ công từ ít nhất hai nguồn thiết kế độc lập. Codex thêm màn hình xem trước ánh xạ tên lớp, đơn vị, chiều tuyến, gốc lý trình, trục tọa độ và tỷ lệ đứng/ngang. Giữ cấu hình TIM_TUYEN để hồi quy.
2. Tách bình đồ, trắc dọc và mặt cắt thành các bộ đọc độc lập. So lý trình tại điểm nối, kiểm soát đoạn đảo chiều, khoảng hở và đường cong biểu diễn bằng đoạn thẳng. Gắn nhãn gần đúng, lưu sai số và từ chối ghép khi có nhiều phương án chưa phân biệt được.
3. Đọc hình học theo hệ tọa độ khai báo. Kiểm tra điểm khống chế, thứ tự trục và đơn vị. Dùng ranh giới có nguồn và mốc thời gian phù hợp. Không đoán EPSG chỉ từ tên tỉnh. Tuyến qua nhiều địa bàn không tự động là lỗi.
4. DEM phải lưu CRS, hệ cao độ, độ phân giải, phạm vi và giá trị thiếu. Thử đoạn ngoài vùng, biên ô, thiếu dải và cao độ bất thường. DEM mẫu chỉ dùng để cảnh báo sơ bộ. Chưa đủ dữ liệu đo đạc thì không đưa ra khối lượng đào đắp chính thức.

**Điều kiện đạt** bảng đối chiếu điểm đầu, giữa, cuối và các điểm đổi dạng cong cho từng mẫu. Thỏa sai số đã được kỹ sư thống nhất trước thử nghiệm. Nếu chưa có sai số tham chiếu thì ghi số đo thực nghiệm và giữ trạng thái cần xem xét.

### M6 • T11 đọc PDF

- Bắt đầu với hai PDF vector được phép sử dụng có đáp án độc lập. Lưu SHA, trang, khung tên, cấp đường, bảng yếu tố cong, tỷ lệ và tọa độ vùng chữ. Tách mẫu phát triển khỏi mẫu nghiệm thu.
- Trong parsers/pdf.py, đọc chữ và vùng bằng PyMuPDF. Xử lý trang xoay, nhiều khung, số thập phân dấu phẩy, ô gộp, đơn vị khác nhau. Phân biệt PDF ảnh, mã hóa, lỗi và trang không có bảng. Không suy đoán dữ liệu ẩn.
- Dùng giao diện LLMProvider hiện có và Fake trong test. Trích xuất cơ bản phải chạy khi thiếu Claude. Chỉ chuyển nội dung ra dịch vụ ngoài khi được phép. Giữ trích đoạn, vị trí, giá trị gốc và giá trị chuẩn hóa để người dùng sửa trước khi nhập.
- Nối định dạng vào Upload, router, worker và UI sau khi parser đạt. Cho phép xem vùng gốc cạnh từng trường. Không tạo tuyến hình học khi PDF chỉ có bảng thông số.

**Điều kiện đạt** hai mẫu có bảng đối chiếu từng trường, số đúng, sai và bỏ trống. Mọi trường được dùng để tính đều có bằng chứng hoặc xác nhận thủ công. PDF scan được chuyển sang hàng chờ OCR riêng.

### M7 • T12 hiển thị IFC

- Kiểm tra thư viện ifcopenshell trên máy đích, khả năng tương thích Python và quyền dùng mẫu IFC 4.3. Chưa đủ thì giữ định dạng ở trạng thái chưa hỗ trợ.
- Tách đọc đơn vị, tọa độ cục bộ, phép đặt, hướng và điểm gốc khỏi chuyển hình học sang GLB. Ghi ma trận, CRS, ID đối tượng và cảnh báo. Dùng worker cho chuyển đổi lớn.
- Kiểm thử mô hình dùng mét, milimét, quay trục, tọa độ lớn, thiếu tham chiếu và hình học lỗi. Có chế độ xem cục bộ khi thiếu định vị. Không đặt mặc định lên bản đồ.
- Nghiệm thu bằng tối thiểu ba điểm khống chế không thẳng hàng, sai số ngang và cao độ riêng, đối chiếu bằng trình xem độc lập. Đo kích thước GLB, thời gian và bộ nhớ trước khi chọn cách chia nhỏ.

### M8 • Thử nghiệm nội bộ và phát hành

| Phép thử | Bằng chứng phải lưu | Khi không đạt |
|---|---|---|
| Cài mới và phục hồi | Phiên bản, mã băm, DB thử và kết quả mở lại | Dừng phát hành, sửa hướng dẫn hoặc chuyển đổi |
| Hồi quy | pytest, Ruff, build, E2E từng định dạng được công bố | Chặn định dạng lỗi, giữ bản ổn định trước |
| Quyền và dữ liệu | Ma trận tài khoản thử, tệp đầu vào và đầu ra từng dự án | Dừng dùng hồ sơ thật nếu có truy cập ngoài phạm vi |
| Độ đúng | Đối chiếu mù với kỹ sư theo từng loại lỗi | Điều tra lỗi bỏ sót và cảnh báo sai, hạ phạm vi công bố |
| Hiệu năng | Cỡ file, số đối tượng, máy, RAM đỉnh, thời gian hàng đợi và xử lý | Đặt giới hạn theo số liệu thực, không giấu lần thất bại |
| Vận hành | Dừng worker giữa chừng, chạy lại, hết dung lượng mô phỏng, mất nền bản đồ | Kiểm tra kết quả cũ nguyên vẹn và chỉ báo lỗi rõ |
| Xuất báo cáo | Đối chiếu phiên bản trước và sau khi thay luật, phục hồi từ bản sao | Không phát hành khi mất dấu nguồn |

Đo thời gian trên cùng máy cho nhóm nhỏ, vừa, lớn. Ghi số lần đo bên cạnh trung vị và p95, tránh suy diễn từ một lần chạy. Với dữ liệu có nhãn, báo riêng TP, FP, FN theo luật, precision = TP/(TP+FP), recall = TP/(TP+FN). Mẫu số 0 ghi chưa đủ mẫu. Báo tỷ lệ không kiểm được riêng. Kỹ sư chọn ngưỡng nghiệm thu trước khi xem tập giữ lại.

Trước thử nghiệm, ghi bản phần mềm, cấu hình, bộ luật, dữ liệu, điểm còn thiếu và người chịu trách nhiệm. Sao lưu DB và tệp cùng thời điểm sau khi dừng ghi. Phục hồi thử ở thư mục khác, so SHA và mở lại ít nhất một kết quả cũ. Khi lỗi nghiêm trọng, ngừng nhận job mới, giữ log, khôi phục bản tương thích và ghi danh sách lần chạy cần xem xét lại. Không tự triển khai hoặc nâng quyền.

## Chương trình dữ liệu cho Anti

Mục tiêu khởi điểm là nguồn đa dạng có thể kiểm tra. Mỗi đợt gửi một lô nhỏ để Codex nghiệm thu trước khi mở rộng. Không tính bản sao, chuyển định dạng hay dữ liệu sinh thử thành nguồn độc lập.

| Đợt | Mục tiêu đề xuất | Bằng chứng hoặc sản phẩm | Mốc sử dụng |
|---|---|---|---|
| A1 | 2 PDF vector và 6 phiếu mâu thuẫn | Trang, vùng, đáp án, trích dẫn, trạng thái quyền sử dụng | M2, M6 |
| A2 | 10 LandXML và 10 DXF từ ít nhất 2 nguồn nếu có | Loại tuyến, vận tốc, đơn vị, CRS, lớp, điểm kiểm soát và lỗi biết trước | M3–M5 |
| A3 | 3 vùng có đặc trưng địa hình khác nhau | DEM, ranh giới theo thời điểm, đường, nước, khu dân cư, độ phủ và nguồn | M4–M5 |
| A4 | 10 PDF và 3 IFC có phép đặt | Nhãn thủ công, điểm khống chế, ví dụ thiếu dữ liệu | M6–M7 |
| A5 | Mở rộng theo nhóm thiếu sau từng đợt thử | Danh sách lỗi khó, trường hợp âm tính, báo cáo trùng và khoảng trống | M8 |

**Quy trình mỗi lô**

1. Anti đọc ANTI.md và danh sách lô đã nhận. Lập danh mục ứng viên, nguồn, quyền, địa bàn, thời gian, định dạng và lý do chọn. Quy ước hiện tại giới hạn agent ở nguồn cục bộ. Nếu cần nguồn ngoài, lập danh sách cần bổ sung để người phụ trách dữ liệu tiếp nhận trong môi trường được phép.
2. Lưu nguyên byte đầu vào ở raw. Với hồ sơ nhạy cảm, chỉ nhận bản đã xử lý quyền và ẩn danh theo phạm vi cho phép. Không đưa thông tin định danh vào báo cáo dùng chung.
3. Chuẩn hóa bên normalized. Với số liệu dùng các trường giá trị gốc, đơn vị gốc, giá trị chuẩn, đơn vị chuẩn, phép chuyển, độ chính xác, vị trí nguồn và trạng thái. Để trống có lý do khi không xác định được. Không đổi thiếu thành 0.
4. Codex kiểm tra 100% đường dẫn, SHA và cấu trúc được hỗ trợ. Đề xuất đối chiếu thủ công ít nhất 10% mỗi nhóm, tối thiểu 5 dòng hoặc toàn nhóm nếu ít hơn. Đối chiếu toàn bộ ngưỡng, điểm khống chế và dữ liệu mâu thuẫn trước khi dùng làm căn cứ.
5. Gom các phiên bản của cùng dự án vào cùng một tập khi chia bộ phát triển, kiểm định và nghiệm thu. Không dùng đáp án của tập nghiệm thu để tinh chỉnh. Báo số dự án độc lập cùng số file.
6. Nếu lô bị trả, giữ nguyên bằng chứng và tạo lần sửa mới. Bàn giao cả raw, normalized, manifest, báo cáo và ghi chú quyền. Git bỏ qua data/drawing nên phải kiểm tra riêng khi chuyển máy mỗi lần.

## Nhật ký giao ca đề xuất

Mỗi lần kết thúc cập nhật STATUS.md với ngày, mốc, người thực hiện, file đã sửa, lệnh đã chạy, số đạt/trượt/bỏ qua, mã lô, SHA, bằng chứng, quyết định còn mở và đúng một việc bắt đầu tiếp theo. Phân biệt rõ dự kiến, đã giao, đang làm, chờ nguồn, đã kiểm tra kỹ thuật và đã duyệt chuyên môn.

**Phiên đầu trên máy mới** kiểm tra bản sao, chạy demo M0, lập lỗi sai số lượng manifest M1 và giao A1 nếu Anti sẵn sàng. Nếu chạy được M0 nhưng thiếu dữ liệu ngoài, tiếp tục M1–M4 trên mẫu hiện có. Bản thử nội bộ có thể giới hạn ở LandXML và DXF bình đồ, ghi rõ các nhóm chưa hỗ trợ.
