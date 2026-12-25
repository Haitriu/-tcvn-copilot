# Tiến độ so với kế hoạch tổng thể (cập nhật 24/12/2026)

Đọc cùng `KE_HOACH_TONG_THE.md` và `PHAN_CONG_DOT_DUET.md`. File này chỉ ghi trạng thái, không đổi kế hoạch.

**Tóm lại:** luồng từ bản vẽ tới mô hình 3D trên bản đồ, kiểm tra, đề xuất phương án và ước tính giao thông đã chạy liền mạch trên một trang. Hệ thống **chưa dùng để kết luận được**: chưa luật nào có chuyên gia duyệt, chưa có hồ sơ thiết kế thật nào để đo độ chính xác, và chưa có bộ luật cho kết cấu cầu.

## Theo mục tiêu ban đầu

| Mục tiêu | Làm được | Chưa làm được |
|---|---|---|
| Tải bản vẽ mọi dạng | LandXML 1.1 và 1.2 (mét hoặc feet, cả siêu cao; nhiều tuyến thì người dùng chọn; mặt cắt chi tiết `CrossSects` chỉ hiện để đối chiếu khi khai mặt cắt), DXF (lớp `TIM_TUYEN`, hoặc người dùng chọn nét trên lớp khác), IFC 4.3 có `IfcAlignment` (đường thẳng, cung tròn, clothoid, dốc đều, cong đứng; nhiều tuyến thì người dùng chọn), PDF vector (bình đồ: đọc nét, người dùng xác nhận và đặt lên bản đồ), ảnh (dò tay), tự vẽ trên bản đồ (có bán kính, chuyển tiếp và siêu cao tại từng đỉnh; lề, dải phân cách, dốc ngang) | DWG (cần lưu thành DXF), IFC chỉ có hình khối (IFC2X3, IFC4), mặt cắt ngang và siêu cao trong IFC, PDF quét hoặc ảnh tự động, trắc dọc và mặt cắt trong PDF |
| Dựng 3D trên bản đồ thật | Dựng nháp cầu vượt mới từ một câu tiếng Việt và tuyến chạm trên bản đồ, tự bo cong, siêu cao do người dùng nhập, tìm địa điểm theo tên (CCR-015, số không nói là giả định). Thân đường, cầu (dầm hộp, dầm chữ I, trụ, xà mũ, mố, bệ, cọc, lan can, cầu dẫn), khai báo cầu bằng biểu mẫu, đặt theo điểm neo hoặc theo tuyến. **Xưởng 3D**: chạm hoặc kéo để sửa, sửa bằng lời, hoàn tác, đo, cắt, tách rời, ước tính uốn, trình tự dựng, lái thử, khối lượng, tải STL, 3MF, STEP | Cốt thép, cáp, gối cầu; sửa hình trong tệp STEP (mới mở để xem và so); nhà thật ngoài lớp OSM thử nghiệm |
| 1. Đạt chuẩn kỹ thuật không | 16 luật đường cao tốc và 13 luật đường đô thị (QCVN 07-4:2023/BXD), chạy ở chế độ minh họa; giao cắt hình học giữa cầu và vật cản, tĩnh không lấy theo quy chuẩn; đo tầm nhìn dừng xe trên trắc dọc và so với lan can cầu, nhà trong gói hiện trạng và vật cản người dùng vẽ trên bình đồ (người dùng nhập cao độ mắt, cao độ vật), có trong báo cáo in | Nút giao, số làn và dải phân cách trong đô thị, luật cầu (TCVN 11823:2017), tính kết cấu; tầm nhìn chỉ báo "có thể bị che" với nhà OSM, chưa tự biết cây, tường, vật trên dải giữa và chưa xét vượt xe |
| 2. Có vi phạm pháp luật không | Hiệu lực của tiêu chuẩn và văn bản ghi trong bản vẽ; vùng mặt bằng do người dùng khoanh; danh mục 30 giấy tờ và bước theo Luật Xây dựng 2025, hai nghị định hướng dẫn và Luật Đường bộ, có trích dẫn, người dùng tự đánh dấu; cấp công trình của tuyến và cầu tính từ mô hình theo Thông tư 34/2026/TT-BXD; tìm điều khoản trong Luật Đường bộ, Luật Xây dựng 2025 và QCVN 117 (sau khi nạp kho) | Hồ sơ thật có đủ và đúng không, thẩm quyền, quy hoạch, chỉ giới; nội dung từng điều khoản |
| 3. Phương án tối ưu hơn | Tự tìm phương án giảm vi phạm, dời đỉnh tuyến trong khoảng người dùng cho phép và ưu tiên phương án chạm ít nhà hơn theo OpenStreetMap, so chi phí sơ bộ theo đơn giá người dùng nhập (CCR-017), so sánh vi phạm và đào đắp sơ bộ, áp dụng thành phiên bản mới, quay lại bản cũ | Xét đất đai khi dời tuyến, tự tối ưu theo chi phí, tối ưu theo giao thông |
| Luồng giao thông | So sánh trước và sau cho một nút có đèn: định thời Webster, độ trễ HCM 2000, đoạn đường BPR | Hiệu chỉnh theo số đếm thật, mô phỏng vi mô, mạng nhiều nút trên giao diện |
| Xuất kết quả | DXF, GLB, IFC 4.3, phiếu Excel (sai phạm, độ phủ luật, văn bản viện dẫn), báo cáo kiểm tra sơ bộ để in A4 hoặc lưu PDF (kết luận, bình đồ, trắc dọc, bảng phát hiện, pháp lý, cầu, lần kiểm giao cắt gần nhất) | Hồ sơ bản vẽ thi công |

## Giới hạn cần nhớ khi xem kết quả

- **Ngưỡng chưa duyệt.** Mọi luật có `verified_by: null`. Chế độ "Chỉ luật đã xác minh" hiện trả "Chưa đủ căn cứ kết luận", và đó là câu trả lời đúng.
- **Cầu** trong mô hình chỉ là hình khối, chưa tính kết cấu. Mục **Chịu tải** trong Xưởng 3D là ước tính dầm đàn hồi để so phương án: không có cáp dự ứng lực, nứt, xoắn, cắt, mỏi, nền móng, và không so với giới hạn nào. Cao độ nền do người dùng nhập, coi như phẳng.
- **Đường đô thị** kiểm theo QCVN 07-4:2023/BXD, chưa gồm các mục liệt kê ở `QUYET_DINH_2026-12-23.md` mục 2. Danh sách vi phạm rỗng không có nghĩa là đạt.
- **Phương án đề xuất** giữ nguyên điểm đỉnh tuyến trừ khi người dùng cho dời, và chưa tính đất phải thu hồi. Chi phí chỉ gồm các khoản người dùng nhập đơn giá. Khối lượng đào đắp chỉ là ước tính trên địa hình 30 m, không tham gia xếp hạng.
- **Bộ đọc PDF** chỉ thử trên PDF tự sinh. Không đoán tỉ lệ: thiếu thì người dùng phải nhập. PDF quá nặng (quá 10 giây hoặc 450 MB) bị từ chối.
- **Ước tính giao thông** chưa hiệu chỉnh. Ví dụ có sẵn là số giả, không phải số liệu Ngã Tư Sở.
- **IFC** đúng lược đồ IFC4X3_ADD2 theo IfcOpenShell, chưa kiểm bằng dịch vụ của buildingSMART, và tim tuyến chưa có hình học đường cong.
- **Mặt cắt ngang** (2D CAD, CCR-004) tính từ mô hình và tải được DXF 1:1. Có khoang rỗng, bệ và cọc khi đã khai; chưa có cốt thép. **Mặt cắt dọc cầu** (CCR-016) cũng tính từ mô hình và tải được DXF 1:1. Các hướng cắt khác vẫn là sơ đồ.
- **Chạy trên GitHub Codespaces** (`DIEN_THOAI.md`) để mở bằng điện thoại. Mới thử bằng máy mô phỏng, chưa thử trên Codespaces và điện thoại thật.
- **AI giải thích lỗi** (mục Kiểm tiêu chuẩn, chỉ khi đã nối AI): diễn giải và gợi ý hướng sửa, không đổi kết quả kiểm. Câu trả lời có số không nằm trong dữ liệu của lỗi thì bị loại; nội dung kỹ thuật bằng chữ vẫn có thể sai.
- **Danh mục hồ sơ pháp lý** (`data/phap-ly/ho-so.yaml`) do Duet soạn, chưa có luật sư duyệt. Đã có Nghị định 217/2026/NĐ-CP, 207/2026/NĐ-CP, tiêu chí đánh giá tác động môi trường (trước và sau 01/03/2027) danh mục thẩm định phòng cháy, và các bước thu hồi đất, bồi thường, tái định cư theo Luật Đất đai hiện hành (áp dụng đến 30/06/2027). Chưa có tiêu chí giấy phép, đăng ký môi trường; chưa có chuyển mục đích đất lúa, đất rừng, giá đất, đầu tư công, đấu thầu và PPP; màn hình ghi rõ các phần này chưa có căn cứ. Cần cập nhật khi có nghị định hướng dẫn Luật 46/2026/QH16 và bản chính thức của luật sửa Luật Phòng cháy, chữa cháy (dự kiến cùng hiệu lực 01/03/2027). Phần đất đai còn thiếu bản chính thức của Nghị quyết 254/2025/QH15 (đổi số ngày phải báo trước khi thu hồi đất) và toàn văn Luật Đất đai 47/2026/QH16; hai trang vanban.chinhphu.vn và congbao.chinhphu.vn đang bị mạng của phiên chặn.
- **Cấp công trình** (`data/phap-ly/cap-cong-trinh.yaml`) chỉ gồm đường cao tốc, đường đô thị và cầu đường bộ. Bảng chưa có kỹ sư duyệt. Thiếu số liệu thì ghi "ít nhất cấp …". Dự án quyết định đầu tư trước 01/7/2026 theo quy định cũ, hệ thống chưa tính cho trường hợp này.
- **Đọc IFC** chỉ lấy tham số tim tuyến. Tệp của phần mềm khác không có mặt cắt ngang đọc được, giống DXF: người dùng khai thêm mặt cắt, đổi được theo lý trình, có vuốt nối và hai bên khác nhau được (và trắc dọc nếu thiếu) thì dựng được thân đường. Cong đứng cung tròn được đọc thành parabol khi lệch không quá 1 cm, quá mức đó hoặc đường cong chuyển tiếp khác clothoid thì bị từ chối. Ba trong bốn tệp mẫu của buildingSMART đọc được nguyên bản. Chưa thử với hồ sơ thật xuất từ phần mềm thiết kế.
- **Giao cắt** với đường OSM chỉ đo tại tim đường, chưa có bề rộng mặt đường. Kết quả có kèm lời báo này.
- **DEM Copernicus 30 m là DSM**, không dùng được cho cao độ thiết kế hay khối lượng. **OSM không phải số liệu khảo sát.**
- **Kho văn bản** có mười văn bản: Luật Đường bộ (hai bản), Luật Xây dựng 135/2025/QH15, Nghị định 217/2026/NĐ-CP (bản hợp nhất), Nghị định 207/2026/NĐ-CP, Thông tư 34/2026/TT-BXD, QCVN 117:2024/BGTVT và ba phần của QCVN 07:2023/BXD: 07-2 (thoát nước), 07-4 (giao thông đô thị), 07-7 (chiếu sáng). Luật 135, Nghị định 207 và ba phần QCVN 07 đọc bằng Tesseract từ bản quét, có lời nhắc đối chiếu bản gốc; phụ lục của Nghị định 207 chưa nạp vì con dấu che tên phụ lục. 22 bảng của ba phần QCVN 07 do Duet chép lại từ ảnh trang, chưa có người thứ hai xem. Bản hợp nhất 146/2026 và bảy phần còn lại của QCVN 07:2023/BXD chưa tra được nội dung. Tìm kiếm so theo từ, không hiểu nghĩa: `hit@5` 0,88 (81/92 câu) và MRR 0,70, sau khi mỗi khoản mang theo tên điều và tên văn bản. 35 trong 92 câu được đặt cho các khoản rút ngẫu nhiên trước khi sửa: 30 câu đúng trước, 33 câu đúng sau. Câu hỏi do Duet tự soạn, chưa có người duyệt.
- **Gói AI cá nhân** (mục Kết nối AI) chạy Claude Code hoặc Codex đã đăng nhập trên máy, dùng cho Hỏi đáp và Rà soát hồ sơ. Đã thử thật với Claude, chưa thử thật với ChatGPT. Chưa dùng cho Duyệt bản vẽ. Chỉ cho một người trên máy của họ.
- **Mở cho người ngoài** (`trien-khai.sh`, `OPEN_SIGNUP=1`): đăng ký hoặc bấm nút Google là dùng được, AI chạy bằng API key của hệ thống và có hạn mức theo người. Mỗi người chỉ thấy dữ liệu của mình. Có đổi và đặt lại mật khẩu, giới hạn dung lượng từng người, sao lưu hằng ngày và khôi phục. Chưa có tên miền thì nhận địa chỉ tạm để thử. Chưa chạy trên máy chủ thật, chưa thử với Google thật.
- **Kho kiến thức kỹ thuật** (`/knowledge`, CCR-003) tách khỏi kho pháp lý, nhận bảng số CSV, XLSX và tài liệu chữ PDF, Word. Nạp tài liệu ở mục Kho văn bản; trong Hỏi đáp, người dùng chọn xem thêm thì các đoạn hiện ở nhóm riêng, không dùng làm căn cứ trả lời. Chưa có dữ liệu thật, chưa đo chất lượng tìm, bảng số chưa có giao diện.
- **Trị số dẫn QCVN 117** trong 9 luật (H-RMIN, H-SPIRAL, H-SE, V-GMAX, V-RCREST, V-RSAG, X-LANE, X-COUNT, X-SHOULDER) khớp bản chính thức khi Duet dò lại ngày 23/12. Đây chưa phải chuyên gia duyệt, `verified_by` vẫn để trống. Bốn luật dẫn TCVN 5729:2012 (H-TANGENT, V-GLEN, X-MEDIAN, G-CUTFILL) chưa dò được vì chưa có bản chính thức.
- Mọi PR vào `main` chỉ có CI kiểm tra, chưa có người thứ hai xem lại, vì Dot và Duet dùng chung một tài khoản.

## Việc chỉ chủ dự án làm được

Các mục khác đã quyết ngày 23/12, xem `QUYET_DINH_2026-12-23.md`.

1. **Kỹ sư ký phiếu duyệt trị số** (`python -m app.drawing.review_sheet`). Chưa có bước này thì không kết quả nào được dùng để kết luận.
2. **Vài hồ sơ thiết kế thật, đã biết đáp án**, để đo bộ đọc và bộ kiểm.
3. Bản TCVN 11823:2017 hợp pháp, để làm bộ luật kết cấu cầu (#58).
4. Số đếm xe thật tại nút cần xét.

## Dữ liệu Dot đã thu (22/12, #81)

21 PDF chính thức, 2.022 trang, kèm bộ kiểm SHA-256 và danh mục nguồn. Chưa tài liệu nào được duyệt hiệu lực hay nạp vào hệ thống thật. Phụ lục 403 trang từng làm worker hết bộ nhớ; bộ đọc đã sửa nhưng chưa chạy lại với chính tệp đó.
