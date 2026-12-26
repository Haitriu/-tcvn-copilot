# Nhật ký Duet · 27/12/2026 · Đọc nét SPLINE và ELLIPSE trong DXF

- Trước đây nét SPLINE và ELLIPSE bị bỏ im lặng, nên tuyến có đường cong vẽ bằng SPLINE bị đứt hoặc cụt. Giờ nét đó được nối vào tuyến rồi đổi thành đoạn thẳng, cung tròn và đường cong chuyển tiếp.
- Thứ tự thử: đúng là thẳng hoặc cung (lệch dưới 2 mm); đường cong chuyển tiếp nối một cung kề; trọn đường cong (thẳng, chuyển tiếp, cung, chuyển tiếp, thẳng); cuối cùng là chuỗi đoạn thẳng và cung. Lệch quá 5 cm thì từ chối và nhắc vẽ lại.
- Với tuyến tự sinh biết trước đáp án, một SPLINE duy nhất trả lại 60, 70, 120, 50, 100 m và R=250 m, sai dưới 0,1 m. Bán kính suy ra luôn kèm cảnh báo.
- Lớp có trên 200 nét cong (đường đồng mức) thì không đọc các nét đó và báo rõ. Nét hỏng cũng được báo.
- Số thứ tự nét đã lưu của dự án cũ không đổi: cụm có SPLINE đứng sau các cụm khác.
- Còn yếu: một SPLINE đi qua nhiều đường cong thường bị từ chối; ELLIPSE thật ra thành nhiều cung bán kính khác nhau, chỉ là gần đúng. Chưa thử với bản vẽ thật.
