"""Sinh `samples/drawing/binh_do_lop_la.dxf`: tuyến mẫu nhưng tim nằm trên lớp tên khác. Mẫu giả, không phải hồ sơ thật.

Chạy từ thư mục gốc: PYTHONPATH=backend python docs/drawing/e2e/make_dxf_sample.py
"""

import ezdxf

SOURCE, TARGET = "samples/drawing/tuyen_mau.dxf", "samples/drawing/binh_do_lop_la.dxf"

doc = ezdxf.readfile(SOURCE)
msp = doc.modelspace()
first = None
for entity in msp:
    if entity.dxf.layer == "TIM_TUYEN":
        entity.dxf.layer = "C-ROAD-CNTR"
        if first is None:
            first = entity
start = first.dxf.start if first.dxftype() == "LINE" else next(iter(first.vertices_in_wcs()))
x, y = start.x, start.y
# Khung bản vẽ khép kín, ranh giải phóng mặt bằng và đường nhánh: đều không phải tim tuyến.
msp.add_lwpolyline([(x - 500, y - 500), (x + 6000, y - 500), (x + 6000, y + 3000), (x - 500, y + 3000)], close=True, dxfattribs={"layer": "KHUNG"})
msp.add_line((x, y + 60), (x + 900, y + 60), dxfattribs={"layer": "RANH_GPMB"})
msp.add_line((x, y - 60), (x + 700, y - 60), dxfattribs={"layer": "RANH_GPMB"})
msp.add_line((0, 0), (300, 0), dxfattribs={"layer": "GHI_CHU"})
doc.saveas(TARGET)
