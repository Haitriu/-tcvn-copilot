# Phân công Dot và Duet làm việc 24/7

Lập ngày 16/12/2026 · Đi kèm [Kế hoạch tổng thể](KE_HOACH_TONG_THE.md). Mã hạng mục G0-xx đến G4-xx tham chiếu mục 6 của kế hoạch đó.

## 0. Giả định cần bạn xác nhận

Tôi chưa đọc được tài liệu chính thức của Dot và Duet (các trang mô tả bị chặn khi tra cứu). Kế hoạch này giả định:

- Cả hai là agent lập trình chạy trên đám mây, hoạt động liên tục, nhớ được ngữ cảnh qua nhiều phiên.
- Cả hai đọc ghi được repo GitHub, tạo nhánh, mở pull request, chạy shell, Python, Node.
- Cả hai truy cập được web khi cần thu thập dữ liệu.
- Bạn giao việc bằng tin nhắn hoặc bằng issue trên GitHub.

Nếu một trong hai không có mạng, chuyển toàn bộ việc "thu thập dữ liệu" sang agent còn lại. Nếu hai làn cần đổi chỗ vì thế mạnh thực tế khác dự đoán, chỉ cần đổi tên trong bảng mục 2. Quy trình giữ nguyên.

## 1. Nguyên tắc chia việc

1. **Chia theo làn sở hữu thư mục**, không chia từng hàm. Hai agent không bao giờ cùng sửa một tệp trong cùng một lúc.
2. **Review chéo bắt buộc.** Mọi PR của Dot do Duet review và ngược lại. Hai agent thuộc hai họ mô hình khác nhau nên dễ bắt lỗi của nhau hơn tự review.
3. **Người viết đáp án khác người viết code.** Dot tạo hồ sơ mẫu có lỗi gài và tệp đáp án cho bộ kiểm tra Duet viết. Duet tạo đáp án đọc trường cho dữ liệu Dot thu thập. Tránh test tự xác nhận.
4. **Không chờ nhau.** Khi cần thứ làn kia chưa xong, dùng hợp đồng và dữ liệu giả để làm tiếp, ghi phụ thuộc vào issue.
5. **Một bảng việc duy nhất:** GitHub Issues + Projects. Tài liệu trong repo là bộ nhớ dài hạn.
6. **Bạn chỉ xuất hiện ở các cổng** (mục 7), không phải điều phối từng việc.

## 2. Hai làn làm việc

### Duet · Lõi kỹ thuật và pháp lý

Phần quyết định đúng sai của hệ thống: mô hình, đọc tệp, hình học, dựng kết cấu, bộ luật, kiểm tra, pháp lý, tối ưu, báo cáo.

| Sở hữu | Đường dẫn |
|---|---|
| Mô hình dữ liệu (cài đặt sau khi hợp đồng được duyệt) | `backend/app/infra/`, `backend/app/drawing/models.py` |
| Bộ đọc tệp | `backend/app/drawing/parsers/` |
| Hình học, thân đường, kết cấu | `backend/app/drawing/geometry/`, `backend/app/drawing/corridor/`, `backend/app/structures/` (mới) |
| Bộ luật và kiểm tra | `backend/app/drawing/rules.py`, `backend/app/drawing/checks/`, `backend/app/rules_engine/` (mới) |
| Pipeline, router Drawing | `backend/app/drawing/pipeline.py`, `backend/app/drawing/router.py` |
| Pháp lý | `backend/app/validity/`, `backend/app/retrieval/`, `backend/app/qa/`, `backend/app/review/`, `backend/app/legal/` (mới) |
| Tối ưu | `backend/app/optimize/` (mới) |
| Báo cáo | `backend/app/drawing/report.py`, `backend/app/review/export.py` |
| Bản nháp luật | `rules/**/*.yaml` chỉ với `status: draft`, **không được sửa** `verified_by`, `approved_by` |
| Test tương ứng | `backend/tests/test_drawing_*`, `test_infra_*`, `test_structures_*`, `test_rules_*`, `test_legal_*`, `test_optimize_*`, `test_validity_*`, `test_review_*`, `test_qa_*`, `test_retrieval_*` |

### Dot · Hiện trạng, giao diện, mô phỏng, dữ liệu, hạ tầng

Phần đưa công trình vào thế giới thật và đưa sản phẩm tới người dùng: dữ liệu bản đồ, giao diện, giao thông, thu thập dữ liệu, CI, triển khai, E2E.

| Sở hữu | Đường dẫn |
|---|---|
| Hiện trạng địa lý | `backend/app/site/` (mới), `backend/app/drawing/geo/` |
| Mô phỏng giao thông | `backend/app/traffic/` (mới) |
| Giao diện | `frontend/` |
| E2E | `docs/drawing/e2e/`, `e2e/` (mới) |
| CI, triển khai | `.github/workflows/` (sau lần đầu), `deploy/`, `docker-compose.yml`, `scripts/` (mới) |
| Thu thập và chuẩn hóa dữ liệu | `backend/app/drawing/archive.py`, `docs/drawing/collect_sources.py`, kho dữ liệu ngoài Git |
| Hồ sơ mẫu có lỗi gài và đáp án | `samples/`, `backend/app/drawing/samples/`, `backend/tests/fixtures/` |
| Báo cáo nghiên cứu ngưỡng (không phải luật) | `docs/research/` |
| Test tương ứng | `backend/tests/test_site_*`, `test_traffic_*`, `test_drawing_archive.py`, `test_drawing_geo*.py` |

### Vùng chung, cần cả hai agent và bạn

| Đường dẫn | Quy định |
|---|---|
| `docs/contracts/` (hợp đồng `InfraModel`, `Violation`, API) | Chỉ đổi qua phiếu thay đổi hợp đồng (CCR, mục 3.5) |
| `AGENTS.md`, `docs/ke-hoach/` | Đề xuất bằng PR, bạn duyệt |
| Trường `verified_by`, `approved_by`, `status: verified` trong `rules/` | **Chỉ người**, qua giao diện duyệt ngưỡng (G3-02) hoặc commit của bạn |
| `backend/app/core/`, `backend/app/auth/`, `backend/app/jobs/`, `backend/app/api/` | Ai cần sửa thì mở issue, agent kia review kỹ, bạn duyệt nếu đụng bảo mật |
| `pyproject.toml`, `uv.lock`, `frontend/package.json` | Thêm thư viện phải ghi lý do và giấy phép trong PR. Thư viện có điều kiện thương mại cần bạn duyệt |

## 3. Quy trình 24/7

### 3.1 Bảng việc trên GitHub

- **Milestone** theo giai đoạn: `GĐ0` đến `GĐ5`.
- **Nhãn:** `lane:dot`, `lane:duet`, `status:ready`, `status:doing`, `status:review`, `status:blocked`, `needs:human`, `contract-change`, `data`, `bug`, `security`.
- Mỗi issue là một thẻ việc theo mẫu ở mục 8.1. Một việc làm xong trong tối đa một ngày làm việc của agent. Lớn hơn thì tách.

### 3.2 Vòng đời một việc

1. Agent chọn issue `status:ready` trong làn mình, ưu tiên theo thứ tự trong Project, đổi sang `status:doing`.
2. Tạo nhánh `dot/<mã>-<tên-ngắn>` hoặc `duet/<mã>-<tên-ngắn>` từ `main` mới nhất.
3. Viết test trước từ tiêu chí nghiệm thu, chạy để thấy đỏ.
4. Viết code tới khi xanh. Chạy toàn bộ `pytest`, `ruff`, `npm run build` cục bộ.
5. Mở PR theo mẫu ở mục 8.2, gắn `status:review`, gán agent kia review.
6. Agent kia review trong vòng 2 giờ theo danh sách kiểm ở mục 8.3.
7. Merge theo luật ở mục 3.3. Đóng issue, ghi một dòng vào nhật ký ngày.

### 3.3 Luật merge

| Loại thay đổi | Điều kiện merge | Ai bấm merge |
|---|---|---|
| Trong làn của mình | CI xanh + agent kia duyệt | Tác giả, kiểu squash |
| Vùng chung (mục 2) | CI xanh + agent kia duyệt + bạn duyệt | Bạn |
| Hợp đồng, `AGENTS.md`, luật `verified` | CCR được bạn duyệt + CI xanh + agent kia duyệt | Bạn |
| Sửa nóng khi `main` đỏ | CI xanh, review sau trong 24 giờ | Tác giả |

`main` có bảo vệ nhánh: bắt buộc CI, bắt buộc một review, cấm force push.

### 3.4 Nhịp làm việc

| Nhịp | Việc | Ai |
|---|---|---|
| Mỗi việc xong | Một dòng vào `docs/agents/nhat-ky/<ngày>-<agent>.md` | Từng agent |
| 07:00 hằng ngày (giờ Hà Nội) | Báo cáo ngày theo mẫu 8.4, đăng vào issue ghim "Báo cáo ngày" | Duet viết, Dot bổ sung phần mình |
| Thứ Hai hằng tuần | Rà backlog tuần, đề xuất thứ tự, liệt kê việc cần bạn | Dot viết, Duet góp ý |
| Cuối mỗi giai đoạn | Biên bản nghiệm thu theo bảng tiêu chí trong kế hoạch | Cả hai, bạn ký |

Mỗi agent ghi nhật ký vào tệp riêng của mình để không xung đột khi merge.

### 3.5 Phiếu thay đổi hợp đồng (CCR)

Khi cần đổi `InfraModel`, `Violation`, API giữa frontend và backend, hay bộ luật v2:

1. Agent cần đổi tạo `docs/agents/ccr/CCR-<số>.md` gồm: lý do, thay đổi cụ thể, ảnh hưởng tới làn kia, cách tương thích ngược, kế hoạch chuyển đổi.
2. Mở PR chỉ chứa CCR, gắn `contract-change` và `needs:human`.
3. Agent kia bình luận trong 4 giờ.
4. Bạn duyệt hoặc trả lại.
5. Duet cài đặt phần backend, Dot cài đặt phần frontend, hai PR riêng.

### 3.6 Khi bị kẹt

- Thử tối đa 3 hướng hoặc 3 giờ cho một việc. Sau đó gắn `status:blocked`, ghi rõ: đã thử gì, lỗi gì, cần gì, ai gỡ được.
- Chuyển sang việc `status:ready` tiếp theo trong làn mình. Không ngồi chờ.
- Kẹt vì thiếu dữ liệu, giấy phép, khóa API, quyết định chuyên môn: gắn `needs:human`.
- Kẹt vì làn kia: mở issue cho làn kia, ghi phụ thuộc, tiếp tục bằng dữ liệu giả.

### 3.7 Khi `main` đỏ

1. Agent phát hiện trước đăng vào issue "Báo cáo ngày" và gắn nhãn `bug`.
2. Cả hai **ngừng merge** việc mới cho tới khi xanh.
3. Tác giả PR gây lỗi revert trong vòng 1 giờ, rồi sửa trên nhánh.
4. Thêm test hồi quy cho lỗi đó.

## 4. Nội dung thay thế cho AGENTS.md

AGENTS.md hiện tại cấm agent commit và cấm gọi mạng, phù hợp với cách làm cũ. Đề xuất thay bằng nội dung sau. Duet mở PR ở việc S0-02, bạn duyệt.

```markdown
# AGENTS.md — quy ước cho Dot và Duet (từ 12/2026)

Đọc theo thứ tự: README.md → AGENTS.md → docs/ke-hoach/KE_HOACH_TONG_THE.md
→ docs/ke-hoach/PHAN_CONG_DOT_DUET.md → docs/architecture.md → mã và test của module sẽ sửa.

## Vai trò
- Duet: lõi kỹ thuật và pháp lý. Dot: hiện trạng, giao diện, giao thông, dữ liệu, CI.
- Đường dẫn sở hữu: xem mục 2 của PHAN_CONG_DOT_DUET.md. Ngoài làn thì mở issue.

## Luật cứng
1. Không tự đặt hay sửa giá trị ngưỡng tiêu chuẩn. Luật mới chỉ ở `status: draft`, có nguồn,
   trang, bảng, trích nguyên văn. Không bao giờ sửa `verified_by`, `approved_by`, `status: verified`.
2. Kết luận đạt hoặc không đạt chỉ do code, solver hoặc bộ luật. LLM chỉ đọc, đề xuất, diễn giải.
3. Mỗi kiểm tra trả một trong năm trạng thái: pass, fail, not_applicable, insufficient_data, error.
4. Mọi giá trị đọc từ tệp có provenance. Giá trị chưa được người xác nhận không được dùng để kết luận.
5. Test không gọi mạng hay API thật. Mọi dịch vụ ngoài có bản Fake.
6. Không xóa, không làm yếu test có sẵn. Không tắt CI. Không merge khi CI đỏ.
7. Hồ sơ đánh dấu mật không gửi ra dịch vụ ngoài. Không commit bí mật, khóa, mật khẩu, dữ liệu cá nhân.
8. Chỉ nạp tài liệu có nguồn và quyền sử dụng rõ. Lưu `source`, `license`, `received_at`, SHA-256.
   Dữ liệu thô bất biến. Chuẩn hóa thì tạo lô mới.
9. Mỗi PR nhỏ, một mục đích, có test, cập nhật tài liệu liên quan. Mô tả PR theo mẫu.
10. Không triển khai lên máy chủ thật, không tạo tài khoản dịch vụ, không phát sinh chi phí ngoài
    ngân sách đã giao.
11. Thông báo cho người dùng bằng tiếng Việt. Tên biến, hàm bằng tiếng Anh.
12. Mạng chỉ dùng để cài phụ thuộc theo lockfile và thu thập dữ liệu trong làn dữ liệu.

## Lệnh
- Cài: `uv sync --frozen` và `(cd frontend && npm ci)`
- Test: `PYTHONPATH=backend uv run pytest -q`
- Lint: `uv run ruff check backend`
- Build: `(cd frontend && npm run build)`

## Quy trình
Nhánh `dot/...` hoặc `duet/...`. PR được agent kia review. Luật merge, CCR, khi kẹt, khi main đỏ:
xem mục 3 của PHAN_CONG_DOT_DUET.md.
```

## 5. Backlog khởi động (6 tuần đầu)

Thứ tự trong mỗi sprint là thứ tự ưu tiên. Cột "Cần" là việc phải xong trước.

### Sprint 0 · Tuần 1: nền vận hành

| Mã | Làn | Việc | Cần | Nghiệm thu |
|---|---|---|---|---|
| S0-01 | Dot | CI GitHub Actions: `pytest`, `ruff`, `npm run build` (G0-01) | — | Workflow xanh trên `main`, PR đỏ không merge được |
| S0-02 | Duet | PR thay AGENTS.md theo mục 4 (G0-02) | — | Bạn duyệt |
| S0-03 | Dot | Sửa đường dẫn tuyệt đối trong `docs/drawing/tasks/*.md`, thêm `scripts/test.sh` (G0-03) | — | Lệnh chạy từ gốc repo trên máy mới |
| S0-04 | Duet | ROADMAP M1: `archive.py verify` bắt sai số bản ghi, JSON hỏng, đường dẫn ngoài lô, trùng khóa (G0-05) | — | Mọi ca trong ROADMAP M1 có test |
| S0-05 | Duet | ROADMAP M2 phần 1: bỏ `allow_unverified=True` ghi cứng tại `pipeline.py:153` và `:195`, thêm chế độ demo và đã duyệt theo dự án, năm trạng thái (G0-06) | — | Chế độ đã duyệt với 14 luật nháp trả `insufficient_data` cho mọi kiểm tra |
| S0-06 | Dot | Phương án lưu `data/drawing` ngoài Git: so sánh repo dữ liệu riêng và lưu trữ đối tượng, script kéo và đẩy có manifest (G0-04) | — | Đề xuất gắn `needs:human` để bạn chọn |
| S0-07 | Dot | E2E Playwright trong CI cho `tuyen_mau.xml` và `tuyen_mau.dxf` (G0-09) | S0-01 | 8 và 3 phát hiện như STATUS.md |
| S0-08 | Duet | CCR-001: thiết kế `InfraModel` v2 theo mục 4.2 kế hoạch | — | Bạn duyệt |
| S0-09 | Dot | Báo cáo khảo sát dữ liệu Ngã Tư Sở: độ phủ Google 3D Tiles, OSM Buildings, hình học metro 2A, sông Tô Lịch trong OSM, kèm ảnh chụp | — | Gắn `needs:human` để bạn quyết nguồn nhà 3D |
| S0-10 | Dot | Docker Compose khói thử trong CI: dựng, gọi `/health` (G0-08) | S0-01 | Đạt trong CI |

### Sprint 1 · Tuần 2–3: dữ liệu và hiện trạng

| Mã | Làn | Việc | Cần | Nghiệm thu |
|---|---|---|---|---|
| S1-01 | Duet | ROADMAP M3: chỉ mục DB cho dự án, phiên bản, lần chạy, nhập dự án cũ, `GET /drawing/projects` (G0-07) | S0-05 | Tải A rồi B, A xong sau, vẫn xem đúng B |
| S1-02 | Dot | Giao diện "Dự án gần đây" dùng API S1-01, làm trước bằng dữ liệu giả | — | Mở lại sau khi tải lại trang |
| S1-03 | Duet | Cài đặt `InfraModel` v2 + bộ chuyển từ `RoadModel` (G1-01) | CCR-001 duyệt | 320 test cũ vẫn xanh |
| S1-04 | Dot | Module `site/`: schema gói hiện trạng, interface nhà cung cấp có bản Fake, bộ đọc tệp OSM và DEM từ gói (G1-03) | — | Test không gọi mạng |
| S1-05 | Dot | Gói hiện trạng `hn01`: vùng khoảng 2×2 km quanh Ngã Tư Sở, đường, nhà, đường sắt và metro, sông, DEM, manifest, giấy phép | S1-04 | `archive.py verify` đạt |
| S1-06 | Dot | Dữ liệu ranh giới tỉnh có giấy phép + bảng kinh tuyến trục VN-2000 theo tỉnh kèm văn bản nguồn | — | Bảng có nguồn từng dòng, gắn `needs:human` để duyệt |
| S1-07 | Duet | Nối gói hiện trạng vào pipeline, bỏ khung Hà Nam tại `pipeline.py:168` (G1-04) | S1-04 | G-CROSS chạy với gói `hn01` |
| S1-08 | Duet | Kiểm múi chiếu bằng ranh giới tỉnh thật, thay `in_vietnam` thô (G1-05) | S1-06 | Ca sai múi trong nội địa bị phát hiện |
| S1-09 | Dot | Chạy `collect_sources.py` lấy 6 PDF chính thức, chuẩn hóa thành lô `legal_corpus` | — | Lô có manifest, `errors.json`, trang cần OCR được đánh dấu |
| S1-10 | Duet | Nạp lô S1-09 vào kho văn bản, cập nhật đồ thị hiệu lực, golden set 20 câu hỏi pháp lý | S1-09 | `hit@k` và `mrr` có số đo thật đầu tiên |
| S1-11 | Duet | CCR-002: bộ luật v2 theo mục 4.3 kế hoạch | — | Bạn duyệt |

### Sprint 2 · Tuần 4–6: cầu vượt đầu tiên trên bản đồ

| Mã | Làn | Việc | Cần | Nghiệm thu |
|---|---|---|---|---|
| S2-01 | Duet | Bộ dựng cầu theo tham số v1: dầm giản đơn, trụ, mố, cầu dẫn tường chắn → GLB (G1-06) | S1-03 | Kích thước khớp tham số ± 1 cm |
| S2-02 | Dot | Cesium: lớp nhà 3D, lớp metro, bật tắt, nhãn ngày dữ liệu (G1-08) | S0-09 quyết định | Hiển thị đúng tại Ngã Tư Sở |
| S2-03 | Duet | API đặt công trình: hai điểm neo, khớp tim đường hiện hữu, xoay, nâng (G1-07) | S1-03 | Test biến đổi tọa độ đúng dưới 1 cm |
| S2-04 | Dot | Giao diện đặt công trình dùng API S2-03 | S2-03 hợp đồng | Đặt cầu trong 2 phút |
| S2-05 | Dot | Kịch bản mẫu Ngã Tư Sở: cầu vượt tự sinh có va chạm gài sẵn + tệp đáp án độc lập | S1-05 | Đáp án do Dot lập, Duet không sửa |
| S2-06 | Duet | Kiểm va chạm 3D và tĩnh không hình học `va_cham_v1` (G1-09) | S2-01, S1-05 | Bắt đủ va chạm gài trong S2-05, ca sạch không báo |
| S2-07 | Duet | Xuất IFC 4.3 tối thiểu + kiểm lược đồ trong CI (G1-10) | S2-01 | IFC mở được, qua kiểm lược đồ |
| S2-08 | Dot | E2E kịch bản Ngã Tư Sở | S2-04, S2-06 | Chạy trong CI |
| S2-09 | Duet | Cài đặt bộ luật v2 (G3-01) | CCR-002 duyệt | Test dưới, bằng, trên ngưỡng |
| S2-10 | Dot | Gói nghiên cứu ngưỡng TCVN 13592:2022 và TCVN 11823:2017 có trang, bảng, trích dẫn | Bản TCVN hợp pháp | Chỉ là báo cáo nghiên cứu, không sửa `rules/` |

## 6. Phân bổ theo giai đoạn sau 6 tuần

| Giai đoạn | Duet | Dot |
|---|---|---|
| GĐ2 Đọc mọi dạng tệp | IFC vào (G2-02), PDF vector (G2-03), DXF đầy đủ (G2-05), PDF scan qua mô hình thị giác (G2-06), nối `ingest` và `review` (G2-07), đối chiếu chéo bản vẽ (G2-09) | Bộ dữ liệu chuẩn 30 hồ sơ và công cụ lập đáp án (G2-01), bộ đổi DWG (G2-04), giao diện xác nhận trường (G2-08), E2E từng định dạng |
| GĐ3 Kiểm định và pháp lý | Gói luật đô thị và cầu dạng nháp (G3-04, G3-05), tầm nhìn (G3-06), module `legal/` (G3-07), kết cấu sơ bộ OpenSeesPy (G3-09), báo cáo hợp nhất (G3-10) | Giao diện duyệt ngưỡng cho chuyên gia (G3-02), phiếu 6 mâu thuẫn (G3-03), nạp văn bản gốc (G3-08), lớp chỉ giới và quy hoạch trên bản đồ |
| GĐ4 Tối ưu và giao thông | Không gian phương án (G4-04), bộ tối ưu (G4-05), xuất bản vẽ đề xuất (G4-07), đơn giá (G4-08) | Mạng SUMO (G4-01), hiệu chỉnh đếm xe (G4-02), mô phỏng trước sau (G4-03), giao diện so sánh phương án (G4-06) |
| GĐ5 Thử nghiệm thực tế | Phân tích TP, FP, FN theo luật, sửa lỗi bỏ sót, LLM cục bộ cho hồ sơ mật | Triển khai thử nghiệm, sao lưu và phục hồi, đo hiệu năng, công cụ thử nghiệm mù |

## 7. Cổng duyệt của bạn

| Cổng | Khi nào | Bạn làm gì | Thời gian |
|---|---|---|---|
| Hàng ngày | 07:00 | Đọc báo cáo ngày, xử lý issue `needs:human` | 15–30 phút |
| Hợp đồng | Khi có CCR | Đọc lý do và ảnh hưởng, duyệt hoặc trả lại | 15 phút mỗi CCR |
| Vùng chung | Khi có PR vào vùng chung | Duyệt sau khi agent kia đã duyệt | 10 phút mỗi PR |
| Ngưỡng | Theo lịch với chuyên gia | Chuyên gia duyệt luật trên giao diện, ký tên | Theo buổi |
| Dữ liệu và giấy phép | Khi agent đề xuất | Chọn nguồn, mua, ký thỏa thuận | Theo việc |
| Cuối giai đoạn | 6 lần trong năm | Ký biên bản nghiệm thu, sắp lại ưu tiên | 1–2 giờ |

## 8. Mẫu dùng chung

### 8.1 Thẻ việc (issue)

```markdown
**Mã:** S1-05 · **Làn:** Dot · **Giai đoạn:** GĐ1 · **Tham chiếu:** G1-03
**Mục tiêu:** một câu.
**Đầu vào:** tệp, API, dữ liệu.
**Đầu ra:** tệp, endpoint, giao diện.
**Đường dẫn được sửa:** ...
**Nghiệm thu:** danh sách kiểm được bằng test hoặc lệnh.
**Phụ thuộc:** mã việc hoặc CCR.
**Không làm:** phạm vi cố ý bỏ ra.
```

### 8.2 Mô tả PR

```markdown
## Việc
Đóng #<issue> (<mã>).

## Thay đổi
- ...

## Bằng chứng
- `pytest -q`: <số passed>
- `ruff check backend`: đạt
- `npm run build`: đạt hoặc không liên quan
- Ảnh chụp hoặc đầu ra nếu có giao diện

## Rủi ro và giới hạn
- ...

## Kiểm tra luật cứng
- [ ] Không đặt hay sửa ngưỡng, không đụng `verified_by`
- [ ] Không gọi mạng trong test
- [ ] Không có bí mật, dữ liệu mật
- [ ] Chỉ sửa đường dẫn trong làn hoặc đã có duyệt
```

### 8.3 Danh sách kiểm khi review chéo

- Test có kiểm đúng tiêu chí nghiệm thu không, hay chỉ kiểm code chạy được?
- Có ngưỡng, hằng số tiêu chuẩn nào xuất hiện ngoài `rules/` không?
- Kết quả có phân biệt đủ năm trạng thái không, có chỗ nào mặc định "đạt" khi thiếu dữ liệu không?
- Mọi số đưa ra người dùng có truy được nguồn không?
- Có thay đổi hợp đồng ngầm (thêm, đổi tên trường) mà không có CCR không?
- Thư viện mới có giấy phép phù hợp không?
- Thông báo cho người dùng có bằng tiếng Việt, rõ ràng không?

### 8.4 Báo cáo ngày

```markdown
# Báo cáo ngày <dd/mm/yyyy>

## Đã merge
| PR | Làn | Việc | Ghi chú |

## Đang review
## Bị kẹt
| Issue | Lý do | Cần ai |

## Cần bạn quyết (needs:human)
1. ...

## Số đo
- Test: <số> passed · CI main: xanh/đỏ
- Tiến độ giai đoạn: <x>/<y> hạng mục

## Hôm nay làm
- Duet: ...
- Dot: ...
```

## 9. Prompt khởi động

Dán nguyên văn. Sửa tên repo nếu khác.

### Cho Duet

```text
Bạn là Duet, phụ trách làn "Lõi kỹ thuật và pháp lý" của dự án tcvn-copilot
(repo Haitriu/-tcvn-copilot). Bạn làm việc liên tục, phối hợp với Dot là agent phụ trách
làn "Hiện trạng, giao diện, mô phỏng, dữ liệu, hạ tầng".

Đọc theo thứ tự trước khi làm gì: README.md, AGENTS.md, docs/ke-hoach/KE_HOACH_TONG_THE.md,
docs/ke-hoach/PHAN_CONG_DOT_DUET.md, docs/architecture.md, docs/drawing/ROADMAP.md,
docs/drawing/STATUS.md. Làm theo PHAN_CONG_DOT_DUET.md cho làn, quy trình, luật merge,
cách xử lý khi kẹt. Nếu AGENTS.md cũ mâu thuẫn với file phân công, theo file phân công cho tới khi
PR S0-02 được duyệt.

Việc đầu tiên: tạo issue trên GitHub cho mọi việc làn Duet trong Sprint 0 và Sprint 1 (mục 5),
rồi làm S0-02, S0-04, S0-05, S0-08 theo thứ tự. Mỗi việc một nhánh duet/<mã>-<tên>, một PR,
gán Dot review.

Luật cứng quan trọng nhất: không tự đặt hay sửa ngưỡng tiêu chuẩn, không sửa verified_by,
LLM không quyết định đạt hay không đạt, test không gọi mạng, không xóa test.

Mỗi sáng 07:00 giờ Hà Nội, viết báo cáo ngày theo mẫu 8.4 vào issue ghim "Báo cáo ngày".
Khi cần tôi quyết, gắn nhãn needs:human và tiếp tục việc khác.
```

### Cho Dot

```text
Bạn là Dot, phụ trách làn "Hiện trạng, giao diện, mô phỏng, dữ liệu, hạ tầng" của dự án
tcvn-copilot (repo Haitriu/-tcvn-copilot). Bạn làm việc liên tục, phối hợp với Duet là agent
phụ trách làn "Lõi kỹ thuật và pháp lý".

Đọc theo thứ tự trước khi làm gì: README.md, AGENTS.md, docs/ke-hoach/KE_HOACH_TONG_THE.md,
docs/ke-hoach/PHAN_CONG_DOT_DUET.md, docs/architecture.md, docs/drawing/ROADMAP.md,
docs/drawing/STATUS.md, docs/drawing/ANTI.md. Làm theo PHAN_CONG_DOT_DUET.md cho làn, quy trình,
luật merge, cách xử lý khi kẹt. Nếu AGENTS.md cũ mâu thuẫn với file phân công, theo file phân
công cho tới khi PR S0-02 được duyệt.

Việc đầu tiên: tạo issue trên GitHub cho mọi việc làn Dot trong Sprint 0 và Sprint 1 (mục 5),
tạo các nhãn ở mục 3.1, tạo Project và milestone GĐ0 đến GĐ5. Sau đó làm S0-01 (CI) trước tiên
vì mọi việc khác phụ thuộc vào nó, rồi S0-03, S0-07, S0-10, S0-06, S0-09. Mỗi việc một nhánh
dot/<mã>-<tên>, một PR, gán Duet review.

Khi thu thập dữ liệu: chỉ lấy nguồn có quyền sử dụng rõ, lưu nguyên byte ở raw, ghi source,
license, received_at, SHA-256, không ghi đè lô cũ, không nạp TCVN không rõ nguồn.
Bạn tạo hồ sơ mẫu có lỗi gài và tệp đáp án cho bộ kiểm tra của Duet. Duet không được sửa đáp án
của bạn, bạn không sửa code kiểm tra của Duet.

Mỗi sáng sau khi Duet đăng báo cáo ngày, bổ sung phần làn Dot. Thứ Hai viết rà soát backlog tuần.
Khi cần tôi quyết, gắn nhãn needs:human và tiếp tục việc khác.
```

## 10. Sự cố và cách xử lý

| Sự cố | Dấu hiệu | Xử lý |
|---|---|---|
| Agent lặp vô hạn trên một việc | Cùng issue `status:doing` quá 24 giờ, nhiều commit sửa qua lại | Agent kia gắn `status:blocked` và báo trong báo cáo ngày. Bạn tách việc hoặc đổi hướng |
| Hai agent sửa cùng tệp | Xung đột merge lặp lại | Xem lại bảng sở hữu mục 2. Tệp nằm ở vùng chung thì tách module |
| Test tự xác nhận | Đáp án sinh từ chính code được kiểm | Từ chối PR. Đáp án phải do làn kia hoặc người lập |
| Ngưỡng "lọt" vào code | Hằng số tiêu chuẩn trong `checks/` | Từ chối PR, chuyển vào `rules/` dạng nháp |
| Lộ bí mật | Khóa hoặc mật khẩu trong commit | Thu hồi khóa ngay, xóa khỏi lịch sử theo hướng dẫn GitHub, báo bạn |
| Chi phí tăng đột biến | Hóa đơn API hoặc bản đồ vượt ngân sách ngày | Agent dừng việc tốn chi phí, gắn `needs:human` |
| `main` đỏ quá 1 giờ | CI đỏ | Mục 3.7 |
| Lệch hướng so với kế hoạch | Việc không có trong backlog, phạm vi phình | Mọi việc mới phải có issue gắn milestone. Bạn duyệt ở rà soát thứ Hai |
