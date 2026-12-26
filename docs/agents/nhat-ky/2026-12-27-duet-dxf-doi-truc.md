# Nhật ký Duet · 27/12/2026 · Bản vẽ DXF ghi X là hướng Bắc

- Trắc địa Việt Nam hay ghi X là hướng Bắc, Y là hướng Đông. Bản vẽ DXF dựng theo cách đó trước đây chỉ được nhắc "đổi chỗ X và Y", người dùng phải tự sửa tệp.
- Giờ `parsers/dxf.py` tự đổi chỗ hai trục khi tọa độ chỉ khớp hệ dự án theo cách đó, dùng được cả với bản vẽ milimét. Đổi trục là phép lật nên chiều rẽ của đường cong cũng đảo theo. Kết quả luôn kèm dòng báo để người dùng đối chiếu trên bản đồ.
- Bản vẽ có thứ tự trục thông thường không bị đổi: khoảng tọa độ Đông và Bắc của VN-2000 ở Việt Nam không chồng nhau.
- Một đột biến lọt (thử đổi trục trước) là tương đương vì lý do trên.
- Còn yếu: tọa độ cục bộ không theo hệ dự án vẫn chỉ cảnh báo. Mới thử bằng tệp tự tạo.
