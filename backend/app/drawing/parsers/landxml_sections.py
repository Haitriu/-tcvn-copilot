"""Mặt cắt ngang chi tiết (CrossSects) trong LandXML, chỉ để người dùng đối chiếu khi khai mặt cắt.

Chuẩn chỉ ghi bề rộng và độ dốc từng dải, không ghi dải nào là làn xe, lề hay mái. Vì vậy không tự đổi thành
`TypicalSection`: đoán sai sẽ làm sai phần kiểm bề rộng làn và lề.
"""

import itertools

from app.drawing.parsers.landxml import _METRES, _NS, LandXMLError, _guard, _number, _open
from lxml import etree as ET
from pydantic import BaseModel

_MAX_SURFACES = 6
_Piece = tuple[float, float, float]  # từ, đến (m, tính từ tim ra) và độ dốc (%)


class Strip(BaseModel):
    """Một dải dốc đều. `start`, `end` là khoảng cách tới tim, tính bằng mét."""

    start: float
    end: float
    slope_pct: float


class SectionSurface(BaseModel):
    name: str
    left: list[Strip]
    right: list[Strip]


class DrawnSection(BaseModel):
    """`outward`: dấu của độ dốc là chiều ra xa tim (âm là thấp dần). Sai thì dấu theo phần mềm xuất tệp."""

    sta: float
    count: int
    varies: bool
    outward: bool
    surfaces: list[SectionSurface]


def _strips(pieces: list[_Piece]) -> list[Strip]:
    """Bỏ mảnh quá hẹp và nối các mảnh liền nhau cùng độ dốc."""
    out: list[Strip] = []
    for start, end, slope in pieces:
        if end - start < 0.005:
            continue
        if out and abs(out[-1].slope_pct - slope) < 0.05:
            out[-1].end = round(end, 3)
        else:
            out.append(Strip(start=abs(round(start, 3)), end=round(end, 3), slope_pct=round(slope, 2)))
    return out


def _upper(points: list[tuple[float, float]]) -> list[_Piece]:
    """Mép trên của đường gấp khúc hoặc đa giác, chia tại từng điểm và tại tim."""
    edges = [sorted(e) for e in itertools.pairwise(points)]
    out = []
    for a, b in itertools.pairwise(sorted({x for x, _ in points} | {0.0})):
        middle = (a + b) / 2
        over = [
            (za + (zb - za) * (middle - xa) / (xb - xa), (zb - za) / (xb - xa) * 100)
            for (xa, za), (xb, zb) in edges
            if xa < middle < xb
        ]
        if over:
            out.append((a, b, max(over)[1]))
    return out


def _surface(nodes: list[ET._Element], factor: float) -> tuple[SectionSurface, bool, float]:
    """Mặt, dấu dốc có tính ra xa tim không, và cao độ lớn nhất để xếp mặt trên cùng lên đầu."""
    left: list[Strip] = []
    right: list[Strip] = []
    outward, heights = True, []
    for node in nodes:
        side = node.get("side", "both")
        rows, formats = [], set()
        for p in node.findall(_NS + "CrossSectPnt"):
            values = (p.text or "").split()
            if len(values) < 2:
                raise LandXMLError("Thiếu số liệu CrossSectPnt")
            rows.append((_number(values[0], "CrossSectPnt"), _number(values[1], "CrossSectPnt")))
            formats.add(p.get("dataFormat", "Offset Elevation"))
        if not rows:
            continue
        if formats == {"Slope Distance"}:
            if side not in ("left", "right"):
                raise LandXMLError("CrossSectPnt dạng dốc và khoảng cách phải ghi rõ bên trái hoặc phải")
            outward, x, pieces = False, 0.0, []
            for slope, width in rows:
                if width < 0:
                    raise LandXMLError("Khoảng cách trong mặt cắt không hợp lệ")
                pieces.append((x, x + width * factor, slope))
                x += width * factor
            (left if side == "left" else right).extend(_strips(pieces))
        elif formats == {"Offset Elevation"} and len(rows) > 1:
            points = [(x * factor, z * factor) for x, z in rows]
            if side == "left" and min(x for x, _ in points) >= 0:
                points = [(-x, z) for x, z in points]
            heights += [z for _, z in points]
            upper = _upper(points)
            right += _strips([p for p in upper if p[0] >= 0])
            left += _strips([(-b, -a, -slope) for a, b, slope in reversed(upper) if b <= 0])
        else:
            raise LandXMLError("Mặt cắt trộn hai cách ghi số liệu")
    return SectionSurface(name=nodes[0].get("name") or "Mặt thiết kế", left=left, right=right), outward, max(heights, default=0)


def read_drawn_section(data: bytes, part: int | None) -> DrawnSection | None:
    """Mặt cắt thiết kế ở giữa tuyến được chọn. Không có hoặc không đọc chắc chắn được thì trả None."""
    try:
        with _guard():
            _, unit, alignments = _open(data)
            factor = _METRES[unit]
            crossings = [
                c
                for alignment in alignments[(part or 1) - 1 :][:1]
                for c in alignment.iterfind(f"{_NS}CrossSects/{_NS}CrossSect")
                if c.find(_NS + "DesignCrossSectSurf") is not None
            ]
            if not crossings:
                return None
            crossings.sort(key=lambda c: _number(c.get("sta"), "sta"))
            views = {i: _view(crossings[i], factor) for i in {0, len(crossings) // 2, len(crossings) - 1}}
    except LandXMLError:
        return None
    middle = views[len(crossings) // 2]
    if not any(s.left or s.right for s in middle[0]):
        return None
    return DrawnSection(
        sta=_number(crossings[len(crossings) // 2].get("sta"), "sta") * factor,
        count=len(crossings),
        varies=any(v != middle for v in views.values()),
        outward=middle[1],
        surfaces=middle[0],
    )


def _view(crossing: ET._Element, factor: float) -> tuple[list[SectionSurface], bool]:
    groups: list[list[ET._Element]] = []
    for node in crossing.findall(_NS + "DesignCrossSectSurf"):
        # Hai nửa trái, phải cùng tên là một mặt.
        same = next(
            (g for g in groups if g[0].get("name") == node.get("name")
             and {g[0].get("side"), node.get("side")} == {"left", "right"} and len(g) == 1),
            None,
        )
        if same:
            same.append(node)
        else:
            groups.append([node])
    read = sorted((_surface(g, factor) for g in groups), key=lambda s: -s[2])
    return [s for s, _, _ in read if s.left or s.right][:_MAX_SURFACES], all(o for _, o, _ in read)
