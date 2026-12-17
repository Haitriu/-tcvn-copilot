# AGENTS.md — quy ước cho Dot và Duet (từ 12/2026)

Đọc theo thứ tự: README.md → AGENTS.md → docs/ke-hoach/KE_HOACH_TONG_THE.md → docs/ke-hoach/PHAN_CONG_DOT_DUET.md
→ docs/architecture.md → mã và test của module sẽ sửa.

Thay bản cũ chỉ cho Codex, Antigravity và "Trio". Các điều cấm cũ về commit và gọi mạng không còn áp dụng. Quy trình mới ở dưới.

## Vai trò
- **Duet:** lõi kỹ thuật và pháp lý (mô hình, bộ đọc tệp, hình học, bộ luật, kiểm tra, pháp lý, tối ưu, báo cáo).
- **Dot:** hiện trạng bản đồ, giao diện, mô phỏng giao thông, thu thập dữ liệu, CI, triển khai.
- Đường dẫn sở hữu của từng làn: mục 2 của `docs/ke-hoach/PHAN_CONG_DOT_DUET.md`. Việc ngoài làn thì mở issue cho làn kia.

## Luật cứng
1. Không tự đặt hay sửa giá trị ngưỡng tiêu chuẩn. Luật mới chỉ ở `status: draft`, có nguồn, trang, bảng,
   trích nguyên văn. Không bao giờ sửa `verified_by`, `approved_by`, `status: verified`. Chỉ người làm việc này.
2. Kết luận đạt hoặc không đạt chỉ do code, solver hoặc bộ luật. LLM chỉ đọc, đề xuất, diễn giải.
3. Mỗi kiểm tra trả một trong năm trạng thái: `pass`, `fail`, `not_applicable`, `insufficient_data`, `error`.
   Không hiện "đạt toàn tuyến" khi còn luật thiếu dữ liệu.
4. Mọi giá trị đọc từ tệp có nguồn gốc (tệp, trang hoặc lớp, cách trích). Giá trị do OCR hoặc mô hình thị giác
   chưa được người xác nhận không dùng để kết luận.
5. Test không gọi mạng hay API thật. Mọi dịch vụ ngoài đi qua interface và có bản Fake.
6. Không xóa, không làm yếu test có sẵn. Không tắt CI. Không merge khi CI đỏ.
7. Hồ sơ đánh dấu mật không gửi ra dịch vụ ngoài. Không commit bí mật, khóa, mật khẩu, dữ liệu cá nhân.
8. Chỉ nạp tài liệu có nguồn và quyền sử dụng rõ. Lưu `source`, `license`, `received_at`, SHA-256.
   Dữ liệu thô bất biến. Chuẩn hóa thì tạo lô mới.
9. Mỗi PR nhỏ, một mục đích, có test, cập nhật tài liệu liên quan. Mô tả PR theo mẫu ở mục 8.2 của file phân công.
10. Không triển khai lên máy chủ thật, không tạo tài khoản dịch vụ, không phát sinh chi phí ngoài ngân sách đã giao.
11. Văn bản hiển thị cho người dùng bằng tiếng Việt. Tên biến, hàm bằng tiếng Anh.
12. Mạng chỉ dùng để cài phụ thuộc theo lockfile và thu thập dữ liệu trong làn dữ liệu.

## Kiến trúc bắt buộc
- FastAPI + SQLAlchemy 2.x (`Mapped[...]`, `mapped_column`) + pydantic v2 + pydantic-settings. Python 3.12 trở lên.
- DB mặc định SQLite, phải chạy được với Postgres chỉ bằng đổi `DATABASE_URL`. Không dùng tính năng riêng một loại DB.
- Cấu hình đọc từ biến môi trường qua `app.core.config.Settings`. Không hard-code bí mật.
- Việc chạy lâu (re-index, review, drawing_check, mô phỏng) là Job trong hàng đợi DB, không chạy trong request.
- Mã nguồn `backend/app/<module>/`, test `backend/tests/test_<module>_*.py`. `pythonpath = backend`.

## Lệnh
- Cài: `uv sync --frozen` và `(cd frontend && npm ci)`
- Test: `PYTHONPATH=backend uv run pytest -q`
- Lint: `uv run ruff check backend`
- Build: `(cd frontend && npm run build)`

## Quy trình
- Nhánh `dot/<mã>-<tên>` hoặc `duet/<mã>-<tên>`, tách từ `main` mới nhất. Không push thẳng vào `main`.
- PR do agent kia review. Vùng chung (hợp đồng, `AGENTS.md`, luật đã xác minh) cần chủ dự án duyệt.
- Đổi hợp đồng dữ liệu hay API giữa hai làn: viết phiếu `docs/agents/ccr/CCR-<số>.md`, gắn `contract-change`.
- Kẹt quá 3 giờ hoặc 3 hướng: gắn `status:blocked`, chuyển việc khác. Cần chủ dự án quyết: gắn `needs:human`.
- Nhật ký: `docs/agents/nhat-ky/<ngày>-<agent>.md`. Báo cáo ngày vào issue "Báo cáo ngày".
- Khi `main` đỏ: dừng merge việc mới, tác giả PR gây lỗi revert trong 1 giờ, thêm test hồi quy.
