# Nhật ký Duet · 27/12/2026 · Rà lỗi đọc LandXML

Sửa 8 nhóm lỗi do một agent con rà độc lập tìm ra, có kiểm thử với hình học tính riêng:

- Trước đây cung nằm trước một đoạn thẳng không được đối chiếu với tọa độ trong tệp, nên tệp ghi Đông trước, hướng rẽ hay
  bán kính sai vẫn lọt. Giờ đối chiếu mọi điểm đầu và cuối. Cung không tiếp tuyến với đoạn trước giữ đúng hướng ghi trong
  tệp và có báo góc gãy.
- Báo khi hệ tọa độ trong tệp khác hệ của dự án.
- Bỏ qua trắc dọc hiện trạng, lấy đường đỏ thiết kế; không rõ thì nói đang dùng đường nào.
- Trắc dọc hụt tới 0,5 m thì kéo dài theo độ dốc; hụt nhiều hơn thì thân đường 3D dựng trong đoạn có trắc dọc.
- Nhận lý trình làm tròn, cung thiếu bán kính hoặc chiều dài, đoạn dài 0, điểm tham chiếu `pntRef`.
- Đường cong đứng chồng nhau bị từ chối. Tệp hàng nghìn yếu tố đọc nhanh, không còn chậm theo bình phương.

Còn lại: các mục khác cần cao độ (cầu, đào đắp, tầm nhìn) vẫn báo lỗi khi nằm ngoài đoạn có trắc dọc. Tệp có hai CoordGeom
trong một tuyến chỉ đọc phần đầu.
