# Duet · 26/12/2026 · Siêu cao đường bộ trong IFC 4.3

- **Đọc:** mốc `IfcReferent` loại `SUPERELEVATIONEVENT` + `Pset_Superelevation` (Side, Superelevation), vị trí theo khoảng cách trên tuyến hoặc theo `Pset_Stationing`.
- **Xuất:** mỗi lý trình một mốc cho mỗi bên. Trước đây xuất IFC làm mất siêu cao. IfcOpenShell kiểm lược đồ và luật EXPRESS của một tệp xuất: không có lỗi.
- **Dấu:** tài liệu IFC 4.3 ghi dương cho đường cong rẽ phải, cùng dấu hai bên. Tệp ví dụ của RickBrice/IFC-Alignment-Geometry-Implementation-Guide lại ghi dương khi mặt đường cao dần ra mép. Bộ đọc chọn quy ước làm mặt đường nghiêng về phía bụng mọi đường cong; không quy ước nào hoặc cả hai đều hợp thì bỏ cả bảng và nói lý do. Tệp của dự án có `TCVN_SieuCao` nên đọc thẳng, kể cả bảng nghiêng sai, để phần kiểm tra báo.
- **Tệp công khai đã thử:** hai tệp ví dụ có mốc siêu cao đều bị từ chối. Một tệp nghiêng ra phía lưng đường cong. Tệp kia có mốc tên "End Runoff Left" nhưng ghi `RIGHT`; sửa riêng chỗ đó (bản tạm, không đưa vào Git) thì đọc đúng 8 lý trình.
- **Chưa làm:** mốc trong bản nháp cũ (`IfcAnnotation`, ví dụ MCON-1), mốc `WIDTHEVENT`, mặt cắt ngang của phần mềm khác. Loại chuyển tiếp luôn hiểu là tuyến tính.
