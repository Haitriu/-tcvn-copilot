# G2-08A: Diễn tập xác nhận trường

Mở `index.html` trực tiếp bằng trình duyệt. Trang tự chứa, không cần chạy API, không
cần Internet và không nằm trong bản build ứng dụng. Không dùng bản vẽ thật.

- Mở trường để xem giá trị cạnh ảnh nguồn giả; tên vùng và số trang có cả dạng chữ.
- Khi đang ở nút tên trường, ↑/↓ chuyển trường. Dùng Tab/Space để chọn các mục
  có một giá trị và đã mở nguồn; bấm xác nhận mô phỏng để áp dụng cho nhóm đã chọn.
- Mục thiếu nguồn hoặc có hai giá trị không thể chọn. Tải lại là xóa toàn bộ thao tác.

Kiểm bằng Chromium cục bộ đã cài, từ gốc kho chạy
`(cd e2e && npm ci)` rồi
`E2E_CHROMIUM=/đường/dẫn/chromium node frontend/prototypes/g2-08-review/test.mjs`.
Nếu Playwright đã có Chromium mặc định thì có thể bỏ biến `E2E_CHROMIUM`.
Bài kiểm mở trang file và chặn kết nối HTTP(S).

Đây không phải bước phê duyệt kỹ thuật. Tích hợp thật cần hợp đồng dữ liệu và lưu
xác nhận, phân quyền, và đo với kỹ sư; bốn trường mô phỏng chưa kiểm mốc 100
trường trong 10 phút.
