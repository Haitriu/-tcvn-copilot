# T03 · Đọc DXF

Trạng thái: `done`

- **Mục tiêu** — Đọc bình đồ từ layer tim tuyến và nhận trắc dọc từ bảng riêng.
- **Đầu vào** — Tệp DXF, tên layer tim tuyến và bảng trắc dọc nếu có.
- **Đầu ra** — `RoadModel` với bình đồ và trắc dọc được cung cấp.
- **Đường dẫn được sửa** — `backend/app/drawing/parsers/dxf.py`, `backend/tests/test_drawing_dxf.py`.
- **Tiêu chí xong** — Nhận đúng các đoạn thẳng và cung tròn trong mẫu. Bán kính khớp giá trị mẫu.
- **Phụ thuộc** — T01. Cần có ezdxf.

## Lệnh test

Từ gốc repo (Python 3.12+, uv và Node.js 24 kèm npm):

```bash
bash scripts/test.sh
```

## Kết quả đợt 6

Parser và API đọc bình đồ DXF trên layer `TIM_TUYEN`. Tuyến mẫu dài xấp xỉ 5.000 m, có ba cung bán kính 180 m, 5.000 m và 2.000 m. Hai đường cong chuyển tiếp được ước tính từ dây cung. API trả tim tuyến, cọc Km và các vi phạm bình đồ. Khi thiếu trắc dọc và mặt cắt, hệ thống cảnh báo và bỏ qua các kiểm tra liên quan cùng bước dựng thân đường.

Toàn bộ test đạt `313 passed, 111 warnings`, gồm 8 test DXF mới. Sandbox chặn tín hiệu socketpair nội bộ của TestClient nên lượt chạy dùng `pytest.main` với thời gian chờ selector tối đa 2 ms trong tiến trình test. Lệnh `ruff check backend` đạt.
