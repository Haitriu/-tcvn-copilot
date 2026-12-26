"""Sinh `samples/drawing/mat_cat_mau_gia.pdf`: mặt cắt ngang PDF GIẢ cho kiểm thử, không phải hồ sơ thật.

Chạy từ gốc repo: `.venv/bin/python docs/drawing/e2e/make_section_sample.py`
"""

from pathlib import Path

import pymupdf

type Part = tuple[str, float, str]  # chữ ghi kích thước, bề rộng thật (m), tên dải
#: 4 làn 3,75 m, dải phân cách 1,5 m, làn dừng khẩn cấp 3 m, lề đất 0,75 m. Tổng 24 m. Chỉ ghi tên nửa trái.
PARTS: list[Part] = [
    ("0.75", 0.75, "LE DAT"), ("3.00", 3, "LAN DUNG KHAN CAP"), ("2x3.75", 7.5, "LAN XE"), ("1.50", 1.5, "PHAN CACH"),
    ("2x3.75", 7.5, ""), ("3.00", 3, ""), ("0.75", 0.75, ""),
]  # fmt: skip


def draw(doc: pymupdf.Document, parts: list[Part] = PARTS, note: str = "", scale: float = 36.0, squeeze: float = 1.0) -> None:
    """Vẽ một trang mặt cắt, `scale` điểm giấy trên một mét. `squeeze` khác 1 làm số không còn khớp vị trí."""
    page = doc.new_page(width=1190, height=600)
    total = sum(width for _, width, _ in parts)
    x = left = (1190 - total * scale) / 2
    for i, (size, width, name) in enumerate(parts):
        end = x + width * scale
        page.draw_line((x, 330), (x, 420), width=0.4)
        page.draw_line((x, 300), (end, 300), width=1.2)
        middle = (x + end) / 2
        if squeeze != 1 and i % 2:
            middle += 60 * squeeze
        page.insert_text((middle - pymupdf.get_text_length(size, fontsize=8) / 2, 396), size, fontsize=8)
        # Tên dài của dải hẹp để lệch hàng cho khỏi chồng nhau.
        page.insert_text((middle - pymupdf.get_text_length(name, fontsize=7) / 2, 350 + 11 * (i % 2)), name, fontsize=7)
        x = end
    page.draw_line((x, 330), (x, 420), width=0.4)
    page.draw_line((left, 400), (x, 400), width=0.4)
    page.insert_text(((left + x) / 2 - 12, 414), f"{total:.2f}", fontsize=8)
    page.insert_text((60, 60), "MAT CAT NGANG MAU GIA. Khong phai ho so that.", fontsize=12)
    page.insert_text((60, 80), note, fontsize=9)


if __name__ == "__main__":
    with pymupdf.open() as doc:
        draw(doc, note="Kich thuoc ghi bang m")
        target = Path(__file__).resolve().parents[3] / "samples/drawing/mat_cat_mau_gia.pdf"
        doc.save(target, garbage=4, deflate=True, no_new_id=True)
        print(target, target.stat().st_size, "byte")
