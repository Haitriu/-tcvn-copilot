# AGENTS.md — quy ước làm việc

Riêng Duyệt Đường Drawing, Codex điều phối chính, viết mã, kiểm thử và nghiệm thu. Antigravity thu thập và chuẩn hóa theo docs/drawing/ANTI.md. Phân công này thay thế phân công cũ trong tài liệu lịch sử.

Dự án: **tcvn-copilot**. Đọc `docs/architecture.md` trước khi code.

## Môi trường
- Python 3.12, phụ thuộc đã cài sẵn trong `.venv` của repo chính. KHÔNG cài thêm gói, KHÔNG gọi mạng.
  Nếu thật sự thiếu gói: dừng và ghi rõ tên gói vào báo cáo cuối.
- Chạy test: `<repo-chính>/.venv/bin/python -m pytest -q` (đường dẫn tuyệt đối được ghi trong file nhiệm vụ).
- Lint: `<repo-chính>/.venv/bin/ruff check backend`.
- Mã nguồn: `backend/app/<module>/`, test: `backend/tests/test_<module>_*.py`. `pythonpath = backend` nên import là `from app.core... import ...`.

## Kiến trúc bắt buộc
- FastAPI + SQLAlchemy 2.x (kiểu `Mapped[...]`, `mapped_column`) + pydantic v2 + pydantic-settings.
- DB mặc định SQLite (`sqlite:///./data/app.db`), phải chạy được với Postgres chỉ bằng đổi `DATABASE_URL`. Không dùng tính năng riêng SQLite.
- Mọi phụ thuộc ngoài (LLM, embedding, reranker, lưu trữ file) đi qua interface (`typing.Protocol`/ABC) và có bản **Fake** xác định dùng cho test. Test KHÔNG được gọi mạng hay API thật.
- Cấu hình đọc từ biến môi trường qua `app.core.config.Settings`; không hard-code bí mật.
- Việc chạy lâu (re-index, retrain, review) là **Job** trong hàng đợi DB, không chạy trong request.
- Văn bản hiển thị cho người dùng bằng tiếng Việt; tên biến/hàm tiếng Anh.

## Ràng buộc khi làm nhiệm vụ
- Chỉ sửa file trong thư mục làm việc (worktree). KHÔNG commit, KHÔNG đổi nhánh.
- KHÔNG xoá/làm yếu test có sẵn, KHÔNG stub phụ thuộc chỉ để test qua, KHÔNG sửa `.venv`.
- Hàm công khai có type hint đầy đủ. Không để code chết, không TODO rỗng.
- Kết thúc: in tóm tắt file đã đổi + kết quả lệnh test.
