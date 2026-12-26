# Nhật ký Duet · 26/12/2026 · Rà lỗi bộ đọc bản vẽ

Một agent con không tham gia viết mã đã rà các PR 174 đến 180 bằng bản vẽ tự tạo và tìm ra 10 lỗi. Đây vẫn là AI rà AI, chưa có người xem lại.

Đã sửa, mỗi lỗi có test:

- Đổi hai điểm trên bản đồ sau khi tính tỉ lệ thì tỉ lệ cũ vẫn được dùng. Nay bắt tính lại, máy chủ cũng từ chối.
- Cọc trống cao độ thiết kế bị nối thẳng qua. Nay từ hai cọc liền trở lên thì từ chối, một cọc thì cảnh báo.
- Đổi chiều dài tuyến sau khi điền trắc dọc thì cao độ cuối tuyến sai. Nay bắt dùng lại.
- Lề phía trong và lề không gia cố bị cộng vào lề gia cố, có thể biến sai thành đạt.
- Đường nhánh, đường một chiều bị đọc thành hai chiều.
- Trang lưu xoay ngược bị đổi trái phải. Nay đọc theo hướng chữ, đọc được cả trang xoay 90°, 270°.
- Ghi chú đơn vị nói về cao độ bị hiểu là đơn vị kích thước.
- "R=3.200", "1:2,000", "1:1 000" bị đọc sai.
- Trang trắc ngang làm hỏng việc tự tìm trắc dọc trong bộ hồ sơ.

Mới chỉ cảnh báo, chưa sửa: hai cung cùng chiều nối liền trên bản quét ra bán kính lớn hơn thật tới 37%.

Còn lại cho lượt sau: tách đúng cung ghép trên bản quét; hai tỉ lệ A1 và A3 ghi trên cùng bản vẽ; đối chiếu lý trình đầu của trắc dọc với nhãn Km của bình đồ.
