# Duyệt Đường Drawing | Bắt đầu trên máy khác

Bản bàn giao 15/12/2026 • TCVN-Copilot • mốc Git eb3508c và toàn bộ thay đổi cục bộ tại thời điểm đóng gói.

**Đọc [kế hoạch triển khai](docs/drawing/ROADMAP.md) trước khi giao việc.** Codex điều phối, viết mã và kiểm thử. Anti là Antigravity, phụ trách dữ liệu. Có thể tiếp tục phần mã khi chưa có Anti. Không cần cài Claude hay Trio để chạy demo. Các mô tả Trio trong PLAN.md và CONTEXT.md là lịch sử.

## 1. Khôi phục an toàn

Giải nén ZIP vào thư mục mới. Ưu tiên Linux hoặc WSL2, đặt dự án trong hệ thống tệp Linux. Mở thư mục có pyproject.toml. Bản này không chứa .git, môi trường Python, node_modules, tài khoản, mật khẩu, khóa riêng hay cơ sở dữ liệu đang sử dụng. Giữ bản ZIP gốc để quay lại. Nếu cần lịch sử Git, lấy repo ở mốc eb3508c vào thư mục riêng và so sánh trước khi áp dụng thay đổi. Chỉ clone sẽ thiếu mã Drawing chưa commit và data/drawing.

Trong Bash, chạy từ thư mục gốc trước khi sửa bất cứ tệp nào.

```bash
sha256sum -c SHA256SUMS > /tmp/drawing-check.log && echo 'Đủ tệp và đúng nội dung'
```

Nếu có lỗi, xem tệp báo lỗi và giải nén lại từ bản đáng tin cậy. Danh sách SHA kiểm tra sai lệch khi chuyển máy. Giữ bản sao riêng của ZIP và mã băm bên ngoài. Kho có nghiên cứu thứ cấp, chỉ dùng nội bộ khi chưa rõ quyền phân phối.

## 2. Chuẩn bị môi trường một lần

Máy nguồn dùng Python 3.13.18 và Node 22.23.5. Dự án khai báo Python từ 3.12. Cần uv, Node 22 và npm. Theo AGENTS.md, agent không tự tải gói hoặc gọi mạng. Người quản trị máy mới chuẩn bị phụ thuộc từ nguồn được phép. Nếu máy ngoại tuyến cần sẵn bộ nhớ đệm phù hợp. ZIP không chứa trình cài đặt.

```bash
uv sync --frozen --python 3.13
(cd frontend && npm ci)
source .venv/bin/activate
python backend/app/drawing/archive.py verify demo-20261215
python -m pytest -q backend/tests/test_drawing*.py
ruff check backend
(cd frontend && npm run build)
```

Mốc đối chiếu là 686 bản ghi theo manifest và 134 ca Drawing. Có thể dùng Python 3.12 theo quy ước dự án và chạy lại toàn bộ kiểm thử. Nếu pytest treo, xác định ca bằng `python -m pytest -vv -o faulthandler_timeout=30`. Phiên nguồn từng bị hạn chế socket và phải dùng uvloop cho FastAPI TestClient. Không xóa test để vượt lỗi.

## 3. Chạy demo cục bộ

Dùng thư mục vừa giải nén, chưa có .env hay dữ liệu thật. Mở ba terminal tại gốc dự án. Terminal 1 và 2 cùng chạy đoạn sau.

```bash
source .venv/bin/activate
export PYTHONPATH=backend ENV=dev DATABASE_URL=sqlite:///./data/demo.db
export LLM_PROVIDER=fake EMBEDDER=fake RULES_PATH=data/samples/rules_sample.yaml
```

**Terminal 1** tạo quản trị viên trên DB mới một lần, nhập mật khẩu khi được hỏi. Những lần sau chỉ chạy dòng uvicorn.

```bash
python -m app.auth.create_admin --username admin
python -m uvicorn app.api.main:app --host 127.0.0.1 --port 8000
```

**Terminal 2** xử lý hàng đợi. Thiếu tiến trình này sẽ khiến tác vụ chờ.

```bash
python -m app.jobs.worker
```

**Terminal 3** mở giao diện.

```bash
cd frontend
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Mở http://127.0.0.1:5173 và đăng nhập. Chọn Duyệt bản vẽ. Tạo dự án mẫu, giữ cấu hình mẫu, tải samples/drawing/tuyen_mau.xml, chạy kiểm tra, chọn lỗi, xem vị trí và tải Excel. Thử thêm tuyen_mau.dxf trong dự án riêng. Đối chiếu mốc 8 và 3 phát hiện cùng các cảnh báo bỏ qua. Nếu bản đồ nền trống, kiểm tra WebGL và khả năng tải nền OSM riêng với kết quả tính toán. Dừng bằng Ctrl+C tại từng terminal. Chỉ dùng cấu hình này với dữ liệu mẫu trên máy cá nhân.

Để chạy tự động, đọc docs/drawing/e2e/e2e.cjs. Cần Playwright cùng Chromium có sẵn, tài khoản admin thử nghiệm và ba dịch vụ trên. Truyền E2E_PASSWORD qua môi trường riêng, E2E_OUT khác nhau cho mỗi lần và E2E_FILE lần lượt là tuyen_mau.xml, tuyen_mau.dxf. Không lưu mật khẩu trong tài liệu hoặc nhật ký.

## 4. Tiếp tục với Codex

Dán đoạn sau tại thư mục gốc trên máy mới.

> Bạn tiếp quản Duyệt Đường Drawing. Đọc BAT_DAU.md, AGENTS.md, docs/architecture.md, docs/drawing/ROADMAP.md, STATUS.md và ANTI.md trong docs/drawing. Tôi giao bạn điều phối chính, code, kiểm thử và phối hợp trực tiếp với Antigravity để thu thập và chuẩn hóa dữ liệu có truy xuất nguồn. Kiểm tra bản bàn giao và trạng thái thực tế, bắt đầu từ việc chưa đạt đầu tiên trong M0 rồi M1. Tiếp tục các việc độc lập khi Anti chưa sẵn sàng. Giữ nguyên dữ liệu thô và kết quả cũ, phân biệt demo với xác minh chuyên môn. Cập nhật tiến độ, bằng chứng, tệp thay đổi, hạn chế và việc tiếp theo trong STATUS.md sau mỗi mốc. Không tự commit, push hoặc triển khai.

Nếu Antigravity đã cài và đăng nhập, đọc docs/drawing/run-anti.sh rồi chạy `bash docs/drawing/run-anti.sh` cho từng đợt. Đây là lệnh một lần. Nếu agy bị chặn, chuyển nội dung ANTI.md cho Anti ở môi trường được phép. Đánh dấu đang chờ cho đến khi có lô thực tế và báo cáo nghiệm thu.

## Bản 16/12/2026

Sau khi chuẩn bị phụ thuộc, tại gốc dự án chạy `bash bat-drawing.sh` để dùng cơ sở dữ liệu demo riêng và tài khoản demo. Mở Duyệt bản vẽ → đặt tên → chọn khu vực → Tạo dự án. Dùng Khoanh vùng, chọn tối thiểu 3 đỉnh. Chọn Tự vẽ để đặt tim tuyến hoặc Dò ảnh để gắn nét vào hai mốc. Nhập cao độ và kiểm tra kích thước, xác nhận, bấm Dựng 2D, 3D và rà soát. Đọc giới hạn trong docs/drawing/STATUS.md. Xem quy trình thu thập riêng trong docs/drawing/ANTI.md.
