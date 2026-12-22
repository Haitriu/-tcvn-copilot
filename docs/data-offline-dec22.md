# Dữ liệu thử nghiệm TCVN Copilot ngày 22/12/2026

Dùng trên Linux với các phụ thuộc đã cài theo lockfile của dự án tại a824afe.
Giải nén TCVN-Data-Dec22.zip và TCVN-OSM-261221.zip vào cùng thư mục ngoài Git.
Trong ví dụ, thư mục đó là ../data tính từ gốc repo. Gói chính có bản sao scripts và bản vá Git.
Không đưa tệp thô, DB hay chỉ mục vào Git.

## Tái lập

Chạy từ gốc repo đã có bản vá, trong môi trường Python của dự án, không có .env.
Chỉ dùng gói từ nguồn tin cậy. Đối chiếu mã băm ZIP trước khi giải nén.

```bash
(cd ../data && sha256sum -c PACKAGE.sha256)
python scripts/data_verify.py ../data > ../audit.json
cmp ../audit.json ../data/catalog.json
python -m unittest discover -s scripts -p test_data_verify.py
python ../data/tcvn-data-traffic/normalize.py --output ../rebuilt.csv
cmp ../rebuilt.csv ../data/tcvn-data-traffic/observed_toronto.csv
PYTHONPATH=backend python scripts/data_smoke.py ../data/tcvn-data-20261222 --annex-reference-only
```

Dùng tên CSV đầu ra mới cho mỗi lần tái tạo. Kiểm tra catalog cần cả hai ZIP.
Smoke chỉ cần gói chính. Mỗi lần chạy tạo local-run-* mới dưới tcvn-data-20261222.
Xem run-summary.json, kiểm tra jobs, số trang, trạng thái ready và G-CROSS.
FastAPI TestClient đăng nhập tài khoản thử ngẫu nhiên mật khẩu trong SQLite riêng,
gọi /corpus/upload, chạy worker, đọc /documents, /drawing/references và tạo chỉ mục Fake.
Không kích hoạt chỉ mục. Không dùng DB này làm dịch vụ.

## Phạm vi

- 6 + 15 PDF công bố bởi cơ quan nhà nước, 2.022 trang. Tra theo source, license,
  received_at và sha256 trong catalog.json. Giữ handoff gốc bất biến.
  Khi đọc lô mới, lấy Số ký hiệu từ official-records-verified-v3.json qua matched_pdf_urls.
  Phụ lục dùng chung số văn bản mẹ và có nhãn riêng. Chưa xác nhận hiệu lực pháp lý.
- Chạy đủ 21 PDF đã dừng mã 137 tại 51-bgtvt-kem.pdf (403 trang).
  Tùy chọn trên giữ phụ lục ở kho tra theo trang. Tìm QCVN 41:2024/BGTVT trả trang 1 và 2.
  Bỏ tùy chọn chỉ khi thử lại toàn bộ trên máy đủ tài nguyên. Không có kết luận về nguyên nhân dừng.
- OCR Tesseract vie+eng 250 dpi tách riêng theo SHA và số trang. Lô cũ có chữ 254/258,
  lô mới 481/481. Điểm tin cậy của máy không đo độ chính xác pháp lý. Phải đối chiếu ảnh gốc.
  Không dùng OCR cho tra cứu, lập chỉ mục hoặc kết luận.
- HN01 dùng OSM minh họa theo ODbL và giữ ghi công Copernicus trong LICENSES.md.
  Tuyến 100 km/h là dữ liệu demo. Không dùng DSM để tính cao độ thiết kế hoặc tĩnh không.
  34 địa giới HDX và bảng kinh tuyến chỉ để tham khảo. PBF Việt Nam của Geofabrik
  (© OpenStreetMap contributors) chỉ kiểm SHA theo luồng, chưa nạp vào ứng dụng.
- Toronto theo Open Government Licence – Toronto là mẫu nước ngoài. Giữ ngày giờ địa phương.
  Chưa hiệu chỉnh SUMO Hà Nội. Sáu IFC buildingSMART CC BY 4.0 và ba PDF FHWA chỉ thử
  định dạng. Xem giấy phép từng nguồn trong manifest và ghi công khi sử dụng lại.
  Chưa có 30 bộ hồ sơ Việt Nam đủ quyền, đáp án kỹ sư, dữ liệu khảo sát,
  lưu lượng Hà Nội đồng bộ hoặc bộ TCVN có quyền khai thác.

## Mở rộng danh mục

Chạy python scripts/data_registry.py ../data để đọc catalog.json đã đối chiếu.
Thêm từng cặp --add technical_learning tcvn-data-materials-20261222 cho manifest mới.
Mỗi thư mục bổ sung cần manifest.json. Nhóm pháp luật cần thêm official-records.json.
Gói mở rộng có registry-full.json là ảnh chụp tại thời điểm kiểm tra, độc lập với gói chính.

- legal_current_review chứa nguồn ứng viên để rà soát trước khi dùng cho RAG.
  Chỉ ngày ghi rõ từ nguồn được giữ lại, legal_effect luôn để trống.
  Sáu tệp future_hold bị giữ lại. Không suy ra hiệu lực từ tên nhóm.
- technical_learning giữ mẫu vật liệu và tài liệu kết cấu kèm giấy phép. Không chạy notebook.
- process_and_schedule có metadata Cambridge ở privacy_hold. Không phân phối ZIP gốc
  của bộ tiến độ cho tới khi rà soát. Khi tạo lại từ gói giao, bỏ cặp --add này.
- evidence/benchmarks chứa bản đồ, giao thông và mẫu thiết kế. Các số đếm gồm cả tệp
  giấy phép, siêu dữ liệu và phụ lục. Không dùng danh mục để tự huấn luyện hay tự nạp.

Kết quả API trong evidence.json ghép lần nạp giới hạn với kiểm tra lại cùng DB
bằng include_info=true và tra phụ lục ở phiên TestClient riêng.
Ứng dụng có cảnh báo DEM mẫu mặc định. Không dùng đầu ra này cho cao độ hoặc tĩnh không.
