"""Sinh hai bản vẽ mẫu giả, không phải hồ sơ thật.

- `samples/drawing/binh_do_lop_la.dxf`: tuyến mẫu nhưng tim nằm trên lớp tên khác.
- `samples/drawing/binh_do_cuc_bo.dxf`: thẳng 100 m, cung R=200, thẳng 80 m, vẽ bằng milimét quanh gốc tọa độ.

Chạy từ thư mục gốc: PYTHONPATH=backend python docs/drawing/e2e/make_dxf_sample.py
"""

from math import cos, radians, sin, tan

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

a = radians(45)
end = (200 * sin(a), 200 * (1 - cos(a)))
points = [(-100, 0, 0), (0, 0, tan(a / 4)), (*end, 0), (end[0] + 80 * cos(a), end[1] + 80 * sin(a), 0)]
local = ezdxf.new()
local.units = 4
local.modelspace().add_lwpolyline(
    [((x + 140) * 1000, (y + 30) * 1000, b) for x, y, b in points], format="xyb", dxfattribs={"layer": "TIM_TUYEN"}
)
local.saveas("samples/drawing/binh_do_cuc_bo.dxf")
