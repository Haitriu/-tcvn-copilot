# Nhật ký Duet · 27/12/2026 · Rà lỗi bộ đọc DXF

Một agent soi độc lập các PR #185 tới #192, tìm ra 8 lỗi chạy lại được. Không thấy lỗi ở phần đặt IFC và LandXML. Đã sửa:

1. Tuyến bị ngược chiều khi các nét không lưu đúng thứ tự trong tệp. Giờ đi theo chiều của phần vẽ dài hơn, có báo khi các nét ngược nhau.
2. Tuyến nằm một phần trong khối bị cắt mất phần đó mà không báo. Giờ liệt kê cả tuyến nối liền và để người dùng chọn.
3. Nét SPLINE nối vào tuyến bị bỏ khi lớp còn một nét SPLINE rời.
4. Đỉnh cách nhau dưới 1 cm bị coi là chỗ rẽ nhánh.
5. Bản vẽ milimét cục bộ bị cắt ở khe hở 0,02 mm.
6. Bản vẽ milimét cục bộ có số trùng với tọa độ thật: tuyến 1 km thành 1.000 km.
7. Đường làm trơn bằng PEDIT đọc cả khung điều khiển.
8. SPLINE không kẹp hai đầu đặt sai chỗ. Giờ báo chưa hỗ trợ.

Khối bỏ qua và tệp XREF giờ cũng được báo khi tệp tự tải lên. Còn yếu: tuyến tự đi qua đúng một đỉnh của mình (nhánh vòng) vẫn chưa đọc được, nay có báo.
