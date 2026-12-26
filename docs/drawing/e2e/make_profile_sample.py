"""Sinh `samples/drawing/trac_doc_mau_gia.pdf`: trắc dọc PDF GIẢ cho kiểm thử, không phải hồ sơ thật.

Khớp chiều dài với `binh_do_mau_gia.pdf`. Chạy từ gốc repo: `.venv/bin/python docs/drawing/e2e/make_profile_sample.py`
"""

from pathlib import Path

import pymupdf

LENGTH = 803.17
# Đỉnh: lý trình, cao độ, chiều dài cong đứng. Bán kính: 80/2,5 % = 3200 m và 120/5 % = 2400 m.
VERTICES = [(0.0, 5.0, 0.0), (250.0, 6.25, 80.0), (480.0, 13.15, 120.0), (LENGTH, 6.6866, 0.0)]
ODD = [33.4, 147.85, 268.2, 391.55, 512.3, 655.75]  # cọc lẻ tại công trình
LEFT, K, ROW = 190.0, 0.7056, 46.0  # điểm giấy, mét trên một point ở 1:2000, chiều cao dòng


def elevation(s: float) -> float:
    grades = [(b[1] - a[1]) / (b[0] - a[0]) for a, b in zip(VERTICES, VERTICES[1:], strict=False)]
    z = VERTICES[0][1] + grades[0] * s
    for (at, _, length), g0, g1 in zip(VERTICES[1:-1], grades, grades[1:], strict=False):
        x = s - at
        if x >= length / 2:
            z += (g1 - g0) * x
        elif x > -length / 2:
            z += (g1 - g0) * (x + length / 2) ** 2 / (2 * length)
    return z


def draw(
    doc: pymupdf.Document,
    stakes: list[float],
    rows: tuple[str, ...] = ("design", "ground", "step", "total", "name"),
    decimals: int = 2,
    comma: bool = False,
    offset: float = 0.0,
    radii: tuple[float, ...] = (3200, 2400),
    broken_from: float | None = None,
) -> None:
    """Vẽ một trang trắc dọc. `offset` là lý trình của cọc đầu.

    `broken_from`: từ đây lý trình ghi cộng thêm 300 m mà giấy không giãn theo, như bản vẽ cắt đoạn.
    """
    titles = {
        "design": "CAO DO THIET KE (m)", "ground": "CAO DO TU NHIEN (m)", "step": "KHOANG CACH LE (m)",
        "total": "KHOANG CACH CONG DON (m)", "chainage": "LY TRINH", "name": "TEN COC",
    }  # fmt: skip
    page = doc.new_page(width=1400, height=820)
    top = 500.0
    x = [LEFT + (s - stakes[0]) / K for s in stakes]

    def number(value: float, digits: int = decimals) -> str:
        text = f"{value:.{digits}f}"
        return text.replace(".", ",") if comma else text

    def upright(at: float, middle: float, text: str) -> None:
        width = pymupdf.get_text_length(text, fontsize=7)
        page.insert_text((at + 2.5, middle + width / 2), text, fontsize=7, rotate=90)

    for k, row in enumerate(rows):
        middle = top + (k + 0.5) * ROW
        page.draw_line((40, top + k * ROW), (x[-1] + 20, top + k * ROW), width=0.5)
        page.insert_text((46, middle + 3), titles[row], fontsize=8)
        for i, s in enumerate(stakes):
            if row == "step":
                if i:
                    upright((x[i - 1] + x[i]) / 2, middle, number(s - stakes[i - 1], 2))
                continue
            text = {
                "design": number(elevation(s)),
                "ground": number(4.1 + 0.6 * ((i * 7) % 5) / 5),
                "total": number(s + 300 * (broken_from is not None and s >= broken_from), 2),
                "chainage": f"Km{int((s + offset) // 1000)}+{(s + offset) % 1000:06.2f}",
                "name": f"C{i + 1}",
            }[row]
            upright(x[i], middle, text)
    page.draw_line((40, top + len(rows) * ROW), (x[-1] + 20, top + len(rows) * ROW), width=0.5)
    page.draw_polyline([(a, 440 - 10 * (elevation(s) - 4)) for a, s in zip(x, stakes, strict=True)], color=(0.85, 0, 0))
    for (at, _, length), radius in zip(VERTICES[1:-1], radii, strict=False):
        if stakes[0] <= at <= stakes[-1]:
            page.insert_text((LEFT + (at - stakes[0]) / K - 30, 250), f"R={radius:g} K={length:g}", fontsize=9)
    page.insert_text((60, 60), "TRAC DOC MAU GIA. Khong phai ho so that.", fontsize=12)
    page.insert_text((60, 80), "TL ngang 1:2000, dung 1:200", fontsize=9)


def stakes() -> list[float]:
    return sorted({*(20.0 * i for i in range(41)), *ODD, LENGTH})


if __name__ == "__main__":
    with pymupdf.open() as doc:
        draw(doc, stakes())
        target = Path(__file__).resolve().parents[3] / "samples/drawing/trac_doc_mau_gia.pdf"
        doc.save(target, garbage=4, deflate=True, no_new_id=True)
        print(target, target.stat().st_size, "byte")
        # Bản thứ hai có một cao độ ghi sai, để thử việc người dùng sửa bảng cọc.
        page = doc[0]
        box = page.search_for("11.55")[0]
        page.add_redact_annot(box)
        page.apply_redactions()
        page.insert_text((box.x1 - 1.5, box.y1), "14.55", fontsize=7, rotate=90)
        target = target.with_name("trac_doc_sai_so_gia.pdf")
        doc.save(target, garbage=4, deflate=True, no_new_id=True)
        print(target, target.stat().st_size, "byte")
