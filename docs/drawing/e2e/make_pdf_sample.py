"""Sinh lại `samples/drawing/binh_do_mau_gia.pdf`: bình đồ PDF GIẢ cho E2E, không phải hồ sơ thật.

Chạy từ gốc repo: `.venv/bin/python docs/drawing/e2e/make_pdf_sample.py`
"""

from math import cos, radians, sin, tan
from pathlib import Path

import pymupdf

SCALE = 2000
K = SCALE * 0.0254 / 72  # mét trên một point
ORIGIN = (70.0, 560.0)
# (dài) hoặc (bán kính, góc, hướng); hướng +1 là rẽ trái. Cung đầu R=300 cố ý nhỏ để luật bán kính bắt.
PLAN = [(180.0,), (300.0, 35.0, 1), (160.0,), (700.0, 18.0, -1), (60.0,)]


def main() -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=1190, height=842)
    layers = {name: doc.add_ocg(name, on=True) for name in ("TIM_TUYEN", "DUONG_DONG_MUC", "KHUNG")}

    def at(x: float, y: float) -> tuple[float, float]:
        return ORIGIN[0] + x / K, ORIGIN[1] - y / K

    shape = page.new_shape()
    for i in range(7):
        y = 200 + 80 * i
        shape.draw_bezier((40, y), (380, y - 90), (760, y + 110), (1150, y - 30))
    shape.finish(color=(0.72, 0.62, 0.5), width=0.2, closePath=False, oc=layers["DUONG_DONG_MUC"])
    shape.draw_rect(pymupdf.Rect(20, 20, 1170, 822))
    shape.draw_line((860, 720), (1170, 720))
    shape.draw_line((860, 720), (860, 822))
    shape.finish(color=(0, 0, 0), width=1, oc=layers["KHUNG"])

    x = y = heading = station = 0.0
    ticks = [(0.0, x, y, heading)]
    for part in PLAN:
        if len(part) == 1:
            nx, ny = x + part[0] * cos(heading), y + part[0] * sin(heading)
            shape.draw_line(at(x, y), at(nx, ny))
            x, y, station = nx, ny, station + part[0]
        else:
            radius, sweep, side = part
            cx, cy = x - side * radius * sin(heading), y + side * radius * cos(heading)
            steps = max(1, round(sweep / 9))
            delta = radians(sweep) / steps
            handle = 4 / 3 * tan(delta / 4) * radius
            for k in range(steps):
                nh = heading + side * delta
                nx, ny = cx + side * radius * sin(nh), cy - side * radius * cos(nh)
                shape.draw_bezier(
                    at(x, y),
                    at(x + handle * cos(heading), y + handle * sin(heading)),
                    at(nx - handle * cos(nh), ny - handle * sin(nh)),
                    at(nx, ny),
                )
                x, y, heading = nx, ny, nh
                if k == steps // 2 - 1:
                    px, py = at(x, y)
                    page.insert_text((px + 14 * sin(heading) + 6, py + 22), f"R={radius:g}", fontsize=11)
            station += radius * radians(sweep)
        ticks.append((station, x, y, heading))
    shape.finish(color=(0.85, 0, 0), width=0.7, closePath=False, oc=layers["TIM_TUYEN"])
    shape.commit()
    for sta, px, py, _ in (ticks[0], ticks[-1]):
        tx, ty = at(px, py)
        page.insert_text((tx - 20, ty - 14), f"Km 0+{sta:06.2f}", fontsize=10)
    page.insert_text((875, 745), "BINH DO MAU GIA", fontsize=14)
    page.insert_text((875, 768), "Khong phai ho so that. Chi dung de thu phan mem.", fontsize=9)
    page.insert_text((875, 795), f"TL 1:{SCALE}", fontsize=12)
    target = Path(__file__).resolve().parents[3] / "samples/drawing/binh_do_mau_gia.pdf"
    doc.save(target, garbage=4, deflate=True, no_new_id=True)
    print(target, target.stat().st_size, "byte; dài", round(station, 2), "m")


if __name__ == "__main__":
    main()
