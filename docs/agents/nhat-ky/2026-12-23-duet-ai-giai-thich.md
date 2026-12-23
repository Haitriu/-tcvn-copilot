# Nhật ký Duet · 23/12/2026 · AI giải thích lỗi trong bản vẽ

- `POST /drawing/projects/{id}/violations/{violation_id}/explain`: AI viết vì sao lỗi đáng lo và tối đa 3 hướng sửa. Chỉ chạy khi người dùng bấm, tính vào hạn mức AI như Hỏi đáp.
- Chỉ gửi số liệu của lỗi và đoạn tuyến liên quan. Không gửi tên dự án, tọa độ, tệp bản vẽ.
- Câu trả lời nêu số không có trong dữ liệu gửi đi, hoặc kết luận "đạt chuẩn", "hợp pháp", thì gọi lại một lần rồi bỏ.
- Thử với Claude thật (gói cá nhân, model Sonnet) trên tuyến mẫu: 8 loại lỗi, cả 8 dùng được ngay lần đầu. Chưa có kỹ sư đọc lại các gợi ý.
