# Nhật ký Duet · 26/12/2026 · Bài thử PDF đỏ trên `main`

- `Workflow E2E` đỏ trên `main` sau PR #162, ở `pdf.cjs`: đọc được 1.695,1 m thay vì 786 m. Đó là khoảng cách sau khi nhập điểm 1, trước khi điểm 2 được áp dụng. PR #162 không sửa phần PDF.
- Không tái hiện được qua 31 lần dưới tải nặng, nên chưa biết chắc điểm 2 đến muộn hay bị mất.
- Sửa cả hai phía: ô tọa độ đọc thẳng chữ trong ô; bài thử chờ số mới hiện ra. Bỏ bước nhập điểm 2 thì bài thử đỏ, nên lỗi mất điểm vẫn bị bắt.
