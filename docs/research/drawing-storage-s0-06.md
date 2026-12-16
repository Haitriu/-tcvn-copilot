# S0-06 · Lưu lô Drawing ngoài kho mã

## Quyết định cần chủ dự án

| Phương án | Phù hợp | Đánh đổi |
|---|---|---|
| Repo dữ liệu riêng, đặt riêng tư | Lô nhỏ, ít thay đổi; nhóm muốn duyệt manifest qua Git | File nhị phân lớn làm lịch sử phình; bỏ file không xóa các bản cũ trong lịch sử; kiểm tra hạn mức và quyền trước khi chọn. |
| Lưu trữ đối tượng riêng tư | Nhiều lô hoặc tệp lớn (PDF, IFC, DEM); cần quyền và quy tắc lưu giữ theo kho | Cần quản lý quyền, khóa, phiên bản, sao lưu và chi phí; không mặc định upload hay bật dịch vụ trả phí. |

**Đề xuất:** thử khôi phục một lô tổng hợp qua thư mục đệm cục bộ ngay, chưa mở dịch vụ. Nếu lô thật chủ yếu là tệp lớn, ưu tiên cân nhắc lưu trữ đối tượng; nếu chỉ có vài mẫu nhỏ đã có giấy phép, repo dữ liệu riêng dễ bắt đầu hơn. Chốt nhà cung cấp, quyền đọc/ghi, chính sách lưu giữ và ngân sách với chủ dự án trước khi truyền dữ liệu thật. Không đưa hồ sơ mật, tên người, bí mật hoặc TCVN không rõ quyền vào kho mã hay dịch vụ ngoài. Đặt kho riêng tư không thay thế giấy phép.

## Thử chuyển lô không dùng mạng

Khai báo đủ source, license, received_at và SHA-256 trong manifest. Mã lô mới cho mỗi lần nhận hoặc chuẩn hóa lại; raw không đổi. Chỉ chạy với thư mục nguồn/đích cục bộ do nhóm kiểm soát, đường dẫn cha đã tồn tại và mỗi lần khôi phục sang một thư mục đích mới. Không chạy song song với thao tác tay trên cùng đích.

```bash
python3 scripts/drawing_batch_transfer.py push demo ./data/drawing/anti /tmp/drawing-stage-demo
python3 scripts/drawing_batch_transfer.py pull demo /tmp/drawing-stage-demo /tmp/drawing-restored-demo
```

Script giữ nguyên byte của manifest và các tệp được kê trong đó, kiểm SHA-256 trước và sau khi chép. Tệp phụ không kê khai không được gửi, kể cả Excel; nếu cần phụ lục, duyệt quyền và bổ sung cơ chế kiểm kê riêng. Hai lệnh chỉ làm việc với thư mục cục bộ; không tự push Git hay gọi dịch vụ đám mây. SHA phát hiện thay đổi byte, không chứng minh nguồn đáng tin: đối chiếu checksum hoặc manifest với bản bàn giao đã duyệt, rồi chạy công cụ `archive.py verify` trên thư mục thử. Script không thay thế việc kiểm tra số bản ghi, nội dung và giấy phép của S0-04.

Trước khi dùng thật: thử khôi phục vào thư mục trống, đối chiếu raw, manifest và kết quả verify; ghi người có quyền, thời điểm và SHA-256 manifest. Chỉ cấp quyền ghi cho người tiếp nhận, hạn chế quyền xóa, ghi nhật ký thay đổi và định kỳ thử khôi phục.
