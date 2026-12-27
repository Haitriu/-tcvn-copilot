# Nhật ký Duet · 27/12/2026 · Đặt IFC và LandXML tọa độ cục bộ lên bản đồ

- Trước đây tệp IFC hoặc LandXML dùng tọa độ công trường (gốc gần 0) vẫn được nhận, nhưng tuyến nằm sai chỗ trên bản đồ. Giờ màn hình tải tệp hỏi chỗ đặt, người dùng chọn điểm đầu và điểm cuối như với DXF (CCR-034).
- Thử với tuyến mẫu chuyển về gốc riêng và xoay 30 độ (LandXML), và tệp IFC viết tay bỏ `IfcMapConversion`: đặt lại theo hai đầu đúng thì lệch bản gốc dưới 2 cm và 1 cm trên cả tuyến, danh sách vi phạm không đổi.
- Còn yếu: cao độ giữ như trong tệp, chưa đổi theo mặt đất thật. Tệp có `IfcMapConversion` nhưng sai múi chiếu cũng hiện màn hình này, kèm lời nhắc kiểm lại hệ tọa độ dự án. Chưa thử với tệp thật.
