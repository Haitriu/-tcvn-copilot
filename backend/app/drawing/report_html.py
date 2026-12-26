"""Báo cáo kiểm tra sơ bộ: một tệp HTML tự chứa để in A4 hoặc lưu PDF.

Chỉ đọc kết quả đã lưu, không chạy lại kiểm. Mọi chữ đi qua `el()`, nơi escape tất cả trừ mảnh `Html` do
chính module này dựng, nên dữ liệu người dùng không thể thành thẻ HTML hay SVG.
"""

import hashlib
from base64 import b64encode
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from html import escape
from itertools import accumulate, pairwise
from math import ceil, floor, hypot
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.auth.deps import require_role
from app.core.config import Settings, get_settings
from app.core.db import get_db, utcnow
from app.drawing import index, pipeline
from app.drawing.dossier import MARK_TEXT, NEED_TEXT, Dossier
from app.drawing.geometry import elev_at, point_at
from app.drawing.legal import LegalCheck
from app.drawing.legal_router import project_dossier, project_legal
from app.drawing.models import STREETS, SURFACES, RoadModel, RuleOutcome, Violation
from app.drawing.report import VALIDITY, format_station
from app.drawing.rules import Rule, load_rules, rules_path
from app.infra import store as infra_store
from app.infra.declare import extent
from app.infra.models import Bridge
from app.infra.router import BridgeState, get_bridge, last_sight
from app.infra.sight import SightRecord
from app.infra.site_check import ClearanceFinding, ClearanceRecord

router = APIRouter(prefix="/drawing", tags=["drawing"])

_VN = timezone(timedelta(hours=7))
_ROAD_CLASS = {"cao_toc": "Đường cao tốc", "do_thi": "Đường đô thị"}
_TERRAIN = {"dong_bang": "Đồng bằng", "doi": "Đồi", "nui": "Núi"}
_SEVERITY = {"high": "Cao", "medium": "Trung bình", "low": "Thấp", "info": "Thông tin"}
_STATUS = {
    "pass": "Không thấy vi phạm",
    "fail": "Có phát hiện",
    "not_applicable": "Không áp dụng",
    "insufficient_data": "Không kiểm được",
    "error": "Lỗi khi kiểm",
}
_CROSSING = {"intersects": "Giao nhau", "insufficient_data": "Thiếu dữ liệu", "no_intersection": "Không giao"}
_OBSTRUCTION = {"user": "Vật cản tự khai", "building": "Nhà", "road": "Tim đường"}
_MAX_CROSSINGS = 100  # dòng in ra; phần còn lại chỉ nêu số lượng
_SIGHT = {"met": "Không bị che", "short": "Bị che", "may_be_short": "Có thể bị che", "insufficient_data": "Chưa đủ dữ liệu"}
_SIDE = {"left": "Bên trái", "right": "Bên phải"}
_MAX_STRETCHES = 30  # dòng in ra của mỗi bảng tầm nhìn
_OPS = {">=": "≥", "<=": "≤"}
_LIMITS = (
    "Phần mềm lập báo cáo từ số liệu ghi trong bản vẽ, không kiểm số liệu đó có đúng với thực địa.",
    ("Chỉ kiểm các luật nêu ở mục 4. Tầm nhìn dừng xe chỉ là số đo hình học. Báo cáo này không gồm kết cấu, khả năng chịu lực và "
    "các nội dung ngoài hai phần đó."),
    ("Địa hình (nếu có) lấy từ mô hình bề mặt khoảng 30 m, đường và sông lấy từ OpenStreetMap. Đây không phải số liệu "
    "khảo sát."),
    "Hình bình đồ và trắc dọc chỉ để định vị phát hiện, không thay bản vẽ thiết kế.",
)

_CSS = """
@page{size:A4;margin:14mm 15mm 16mm;@bottom-right{content:"Trang " counter(page) "/" counter(pages);font:8pt sans-serif}
@bottom-left{content:"Báo cáo kiểm tra sơ bộ, cần kỹ sư kiểm tra lại";font:8pt sans-serif}}
*{box-sizing:border-box}
body{margin:0;background:#e9ecef;color:#111;font:9.5pt/1.4 "Segoe UI",Roboto,"Noto Sans","DejaVu Sans",Arial,sans-serif}
main{width:210mm;max-width:100%;margin:12px auto;padding:14mm 15mm;background:#fff}
.hint{max-width:210mm;margin:12px auto 0;padding:8px 12px;border:1px solid #888;background:#fff8dc}
h1{font-size:17pt;line-height:1.2;margin:0 0 1mm}h2{font-size:12pt;margin:5mm 0 1.5mm;border-bottom:.4mm solid #111}
h3{font-size:10pt;margin:3.5mm 0 1mm}p{margin:1.5mm 0}ul{margin:1.5mm 0;padding-left:5mm}
h1,p,li,td,th{overflow-wrap:anywhere}
.sub{font-size:11pt}.note{color:#333;font-size:8.5pt}
.verdict{border:.6mm solid #111;padding:1mm 4mm;margin:2mm 0}.verdict strong:first-child{font-size:11.5pt}
table{width:100%;border-collapse:collapse;table-layout:fixed;font-size:8.5pt;margin:2mm 0}
th,td{border:.2mm solid #777;padding:1mm 1.3mm;text-align:left;vertical-align:top}
thead{display:table-header-group}thead th{background:#e6e6e6}tr{break-inside:avoid}
.meta th,.meta td{padding:.5mm 1.3mm}.meta th{width:42mm;font-weight:600;background:#f3f3f3}.num{text-align:center;font-weight:700}
figure{margin:2mm 0;break-inside:avoid}figcaption{font-size:8.5pt}
svg{display:block;width:180mm;max-width:100%;height:auto;border:.2mm solid #999}
svg text{font-family:"Segoe UI",Roboto,"Noto Sans","DejaVu Sans",Arial,sans-serif;fill:#111;paint-order:stroke;stroke:#fff;stroke-width:.6px}
.sign{break-inside:avoid}.sign td{height:9mm}.sign th{width:55mm;background:#f3f3f3}.sign .tall td{height:26mm}
h2,h3,h2+p,h3+p{break-after:avoid}
.c-no{width:9mm}.c-sta{width:25mm}.c-val{width:19mm}.c-ver{width:20mm}.c-rule{width:24mm}.c-st{width:31mm}.c-cnt{width:16mm}
.c-doc{width:38mm}
@media print{body{background:#fff}main{width:auto;margin:0;padding:0}.hint{display:none}}
"""
_POLICY = (
    f"default-src 'none'; style-src 'sha256-{b64encode(hashlib.sha256(_CSS.encode()).digest()).decode()}'; "
    "base-uri 'none'; form-action 'none'"
)
HEADERS = {
    "Content-Security-Policy": _POLICY + "; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


class Html(str):
    """Mảnh HTML đã an toàn. Chỉ `el` và `join` tạo ra."""


type Child = object


def join(children: Iterable[Child]) -> Html:
    return Html("".join(c if isinstance(c, Html) else escape(str(c)) for c in children))


def el(tag: str, *children: Child, **attrs: object) -> Html:
    """Dựng một thẻ. `class_`, `stroke_width` thành `class`, `stroke-width`; giá trị None bị bỏ."""
    text = "".join(
        f' {k.rstrip("_").replace("_", "-")}="{escape(str(v))}"' for k, v in attrs.items() if v is not None
    )
    return Html(f"<{tag}{text}>{join(children)}" + ("" if tag in ("meta", "br") else f"</{tag}>"))


def number(value: float, digits: int = 3) -> str:
    text = f"{value:,.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return ("0" if text == "-0" else text).translate(str.maketrans(",.", ".,"))


def when(value: datetime | None) -> str:
    if value is None:
        return "không ghi nhận"
    return f"{(value if value.tzinfo else value.replace(tzinfo=UTC)).astimezone(_VN):%d/%m/%Y %H:%M} (giờ Việt Nam)"


def stations(low: float, high: float) -> str:
    return format_station(low) if low == high else f"{format_station(low)} – {format_station(high)}"


def bullets(items: Iterable[Child]) -> Html:
    return el("ul", *(el("li", item) for item in items))


def table(columns: Sequence[tuple[str, str | None]], rows: Iterable[Sequence[Child]], number_first: bool = False) -> Html:
    return el(
        "table",
        el("thead", el("tr", *(el("th", name, class_=css, scope="col") for name, css in columns))),
        el("tbody", *(
            el("tr", *(el("td", cell, class_="num" if number_first and not i else None) for i, cell in enumerate(row)))
            for row in rows
        )),
    )


def fields(rows: Iterable[tuple[str, Child]]) -> Html:
    return el("table", el("tbody", *(el("tr", el("th", k, scope="row"), el("td", v)) for k, v in rows)), class_="meta")


# --- Hình vẽ. Đơn vị của viewBox là mm trên giấy khi in đúng 100%. -------------------------------------------------

_WIDTH = 180.0
_R = 2.1  # bán kính vòng số thứ tự
_STEPS = tuple(m * 10**e for e in range(-1, 5) for m in (1, 2, 5))
_EXAGGERATIONS = (100, 50, 20, 10, 5, 2, 1, 0.5, 0.2, 0.1)


def _step(minimum: float) -> float:
    """Số tròn 1, 2, 5 × 10ⁿ nhỏ nhất không dưới `minimum`."""
    return next((s for s in _STEPS if s >= minimum), minimum)


def _ticks(low: float, high: float, step: float) -> list[float]:
    return [k * step for k in range(ceil(low / step - 1e-9), floor(high / step + 1e-9) + 1)]


def _c(value: float) -> str:
    return f"{value:.2f}"


def _line(x1: float, y1: float, x2: float, y2: float, width: float = 0.2, **attrs: object) -> Html:
    return el("line", x1=_c(x1), y1=_c(y1), x2=_c(x2), y2=_c(y2), stroke="#111", stroke_width=width, **attrs)


def _text(x: float, y: float, text: str, size: float = 2.5, anchor: str = "middle", **attrs: object) -> Html:
    return el("text", text, x=_c(x), y=_c(y), font_size=size, text_anchor=anchor, **attrs)


def _path(points: Iterable[tuple[float, float]], width: float, color: str = "#111", **attrs: object) -> Html:
    d = "M" + "L".join(f"{_c(x)} {_c(y)}" for x, y in points)
    return el("path", d=d, fill="none", stroke=color, stroke_width=width, stroke_linejoin="round", **attrs)


def _badge(x: float, y: float, no: int) -> Html:
    return el(
        "g",
        el("circle", cx=_c(x), cy=_c(y), r=_R, fill="#fff", stroke="#111", stroke_width=0.35),
        _text(x, y + 0.85, str(no), 2.4 if no < 100 else 1.8, font_weight="bold"),
        class_="marker", data_no=no,
    )


def _svg(height: float, label: str, *children: Child) -> Html:
    return el("svg", *children, xmlns="http://www.w3.org/2000/svg", viewBox=f"0 0 {_WIDTH:g} {_c(height)}",
              role="img", aria_label=label)


def _hits(box: tuple[float, float, float, float], other: tuple[float, float, float, float]) -> bool:
    return box[0] < other[2] and other[0] < box[2] and box[1] < other[3] and other[1] < box[3]


def _route_range(road: RoadModel) -> tuple[float, float]:
    last = road.alignment.horizontal[-1]
    return road.alignment.start_station, last.sta_start + last.length


def _spread(low: float, high: float, count: int) -> list[float]:
    return [low + (high - low) * i / count for i in range(count + 1)]


def plan_figure(road: RoadModel, violations: Sequence[Violation], bridges: Sequence[Bridge]) -> Html:
    """Bình đồ xoay cho điểm đầu, điểm cuối nằm ngang; mũi tên chỉ Bắc của lưới tọa độ dự án."""
    start, end = _route_range(road)
    joints = [e.sta_start for e in road.alignment.horizontal]
    joints = joints[:: ceil(len(joints) / 400)]
    grid = sorted({*_spread(start, end, 400), *(s for s in joints if start <= s <= end)})
    raw = {s: complex(*point_at(road, s)) for s in grid}
    chord = raw[end] - raw[start]
    # Tuyến gần khép kín thì không có hướng chính, giữ Bắc lên trên.
    turn = (chord / abs(chord)).conjugate() if abs(chord) > 0.05 * (end - start) else 1
    turned = [z * turn for z in raw.values()]
    left, right = min(z.real for z in turned), max(z.real for z in turned)
    low, high = min(z.imag for z in turned), max(z.imag for z in turned)
    scale = min(150 / max(right - left, 1), 95 / max(high - low, 1))  # mm trên giấy cho mỗi mét
    top, middle = 19.0, (left + right) / 2
    height = top + (high - low) * scale + 21

    def page(z: complex) -> tuple[float, float]:
        z *= turn
        return _WIDTH / 2 + (z.real - middle) * scale, top + (high - z.imag) * scale

    def at(sta: float) -> tuple[float, float]:
        return page(complex(*point_at(road, min(max(sta, start), end))))

    def normal(sta: float) -> tuple[float, float]:
        d = (end - start) / 1000
        (x1, y1), (x2, y2) = at(sta - d), at(sta + d)
        size = hypot(x2 - x1, y2 - y1) or 1
        return (y1 - y2) / size, (x2 - x1) / size  # hướng xuống dưới khi tuyến chạy từ trái sang phải

    def between(a: float, b: float) -> list[tuple[float, float]]:
        return [at(a), *(page(raw[s]) for s in grid if a < s < b), at(b)]

    route = [page(z) for z in raw.values()]
    taken = [(159.0, 0.0, _WIDTH, 17.0), (0.0, height - 9, _WIDTH, height)]  # mũi tên Bắc, dải thước

    def free(box: tuple[float, float, float, float]) -> bool:
        return (
            box[0] > 0.5 and box[1] > 0.5 and box[2] < _WIDTH - 0.5 and box[3] < height - 0.5
            and not any(_hits(box, b) for b in taken)
            and not any(box[0] < x < box[2] and box[1] < y < box[3] for x, y in route)
        )

    bands, leaders, badges, labels = [], [], [], []
    for bridge in bridges:
        points = between(bridge.sta_from, bridge.sta_to)
        bands += [_path(points, 3.4), _path(points, 2.8, "#fff")]
        nx, ny = normal((bridge.sta_from + bridge.sta_to) / 2)
        route += [(px + nx * side, py + ny * side) for px, py in points for side in (-1.8, 1.8)]
    step = _step(24 / scale)
    posts = [start, end, *(s for s in _ticks(start, end, step) if min(s - start, end - s) * scale > 14)]
    names = [(s, format_station(s)) for s in posts]
    names += [((b.sta_from + b.sta_to) / 2, f"Cầu {b.id[:20]}") for b in bridges]
    for sta, name in names:
        (x, y), (nx, ny) = at(sta), normal(sta)
        if not name.startswith("Cầu"):
            labels.append(_line(x - nx * 1.4, y - ny * 1.4, x + nx * 1.4, y + ny * 1.4, 0.3))
        half = len(name) * 0.72
        gap = 3 if any(b.sta_from <= sta <= b.sta_to for b in bridges) else 2
        for side in (1, -1):
            reach = side * (gap + abs(nx) * half + abs(ny) * 1.6)
            cx, cy = x + nx * reach, y + ny * reach
            box = (cx - half, cy - 1.5, cx + half, cy + 1.5)
            if free(box):
                taken.append(box)
                labels.append(_text(cx, cy + 0.9, name))
                break
    missing = []
    for no, v in enumerate(violations, 1):
        if v.sta_to > v.sta_from:
            bands.append(_path(between(v.sta_from, v.sta_to), 1.7, "#a9a9a9"))
        sta = (v.sta_from + v.sta_to) / 2
        (x, y), (nx, ny) = at(sta), normal(sta)
        for reach, slide in ((r * side, s) for r in range(6, 34, 3) for s in (0, 5, -5, 10, -10) for side in (-1, 1)):
            cx, cy = x + nx * reach + ny * slide, y + ny * reach - nx * slide
            box = (cx - _R - 0.4, cy - _R - 0.4, cx + _R + 0.4, cy + _R + 0.4)
            if free(box):
                taken.append(box)
                leaders += [_line(x, y, cx, cy, 0.15), el("circle", cx=_c(x), cy=_c(y), r=0.6, fill="#111")]
                badges.append(_badge(cx, cy, no))
                break
        else:
            missing.append(no)
    bar = _step(20 / scale)
    bar = bar if bar * scale <= 55 else bar / 2
    y = height - 4.5
    ruler = [
        el("rect", x=15, y=_c(y), width=_c(bar * scale / 2), height=1.2, fill="#111"),
        el("rect", x=15, y=_c(y), width=_c(bar * scale), height=1.2, fill="none", stroke="#111", stroke_width=0.2),
        _text(15, y - 1, "0"), _text(15 + bar * scale, y - 1, f"{number(bar)} m"),
        _text(_WIDTH - 5, y + 1, f"Tỉ lệ khoảng 1:{number(round(1000 / scale, -1), 0)} khi in A4 đúng 100%", anchor="end"),
    ]
    north = 1j * turn
    dx, dy = north.real, -north.imag
    cx, cy = 169.5, 8.5
    tip, tail = (cx + dx * 3.5, cy + dy * 3.5), (cx - dx * 5, cy - dy * 5)
    head = [tip, (cx - dy * 1.3, cy + dx * 1.3), (cx + dy * 1.3, cy - dx * 1.3)]
    arrow = [
        _line(*tail, *tip, 0.3), el("polygon", points=" ".join(f"{_c(a)},{_c(b)}" for a, b in head), fill="#111"),
        _text(cx + dx * 5.6, cy + dy * 5.6 + 1, "B", 3, font_weight="bold"),
    ]
    drawing = _svg(height, "Bình đồ tuyến và vị trí phát hiện", *bands, _path((page(z) for z in raw.values()), 0.55), *leaders, *labels, *badges,
                   *ruler, *arrow)
    caption = ["Hình 1. Bình đồ tuyến. Nét đen là tim tuyến, B là Bắc của lưới tọa độ dự án."]
    if violations:
        caption.append(" Dải xám là đoạn có phát hiện, số trong vòng là số thứ tự ở mục 3.")
    if bridges:
        caption.append(" Hai nét song song là cầu đã khai báo.")
    if missing:
        caption.append(f" Không đủ chỗ ghi số {', '.join(map(str, missing))}; xem lý trình trong bảng.")
    return el("figure", drawing, el("figcaption", *caption))


def profile_figure(
    road: RoadModel, violations: Sequence[Violation], bridges: Sequence[Bridge], ground: float | None
) -> Html:
    points = road.alignment.vertical
    if len(points) < 2:
        return el("p", "Không vẽ được trắc dọc: bản vẽ không có số liệu trắc dọc.")
    first, last = points[0].sta, points[-1].sta
    start, end = _route_range(road)
    start, end = min(start, first), max(end, last)
    x0, x1, y0 = 16.0, 171.0, 7.0
    across = (x1 - x0) / (end - start)

    def x(sta: float) -> float:
        return x0 + (min(max(sta, start), end) - start) * across

    def elev(sta: float) -> float:
        return elev_at(road, min(max(sta, first), last))

    bends = [p.sta + side * (p.curve_length or 0) / 2 for p in points for side in (-1, 0, 1)]
    grid = sorted({*_spread(first, last, 400), *(s for s in bends if first <= s <= last)})
    line = [(s, elev(s)) for s in grid]
    decks = []  # (từ, đến, cao độ đáy ở hai đầu)
    for bridge in bridges:
        edges = list(accumulate((s.length for s in bridge.spans), initial=bridge.sta_from))
        decks += [(a, b, s.deck_depth or 0) for (a, b), s in zip(pairwise(edges), bridge.spans, strict=True)]
    levels = [z for _, z in line] + [elev(s) - depth for a, b, depth in decks for s in (a, b)]
    if ground is not None and bridges:
        levels.append(ground)
    bottom, top = min(levels), max(levels)
    fitted = 48 / max(top - bottom, 0.5) / across
    exaggeration = next((k for k in _EXAGGERATIONS if k <= fitted), fitted)
    up = exaggeration * across
    y1 = y0 + (top - bottom) * up + 10  # chừa chỗ trên cho nhãn độ dốc, dưới cho nét thấp nhất

    def y(z: float) -> float:
        return y0 + 7 + (top - z) * up

    # Dải vị trí: mỗi vi phạm một thanh đúng lý trình đầu, cuối; thanh chồng nhau thì xuống hàng.
    rows: list[float] = []
    placed = []
    for no, v in enumerate(violations, 1):
        a, b = x(v.sta_from), x(v.sta_to)
        mid = (a + b) / 2
        head, foot = min(a, mid - _R) - 0.5, max(b, mid + _R) + 0.5
        row = next((i for i, used in enumerate(rows) if used <= head), len(rows))
        rows[row:row + 1] = [foot]
        placed.append((no, v, a, b, mid, row))
    shown = [p for p in placed if p[5] < 14]
    count = min(len(rows), 14)
    y2 = y1 + (count * 5 + 1.5 if count else 0)
    height = y2 + 10

    grid_lines, frame, marks = [], [], []
    level = _step(6 / up)
    for z in _ticks(bottom - 2.5 / up, top + 5 / up, level):
        grid_lines.append(_line(x0, y(z), x1, y(z), 0.1, stroke_opacity=0.45))
        frame.append(_text(x0 - 1.2, y(z) + 0.9, number(z, 1), anchor="end"))
    for sta in _ticks(start, end, _step(20 / across)):
        grid_lines.append(_line(x(sta), y0, x(sta), y2, 0.1, stroke_opacity=0.45))
        frame += [_line(x(sta), y2, x(sta), y2 + 1.2), _text(x(sta), y2 + 4, format_station(sta))]
    frame += [
        el("rect", x=x0, y=y0, width=x1 - x0, height=_c(y2 - y0), fill="none", stroke="#111", stroke_width=0.25),
        _text(1.5, 4.5, "Cao độ (m)", anchor="start"), _text((x0 + x1) / 2, y2 + 8, "Lý trình"),
        _text(x1, 4.5, f"Phóng đại đứng {number(exaggeration, 2)} lần", anchor="end"),
    ]
    if count:
        frame += [_line(x0, y1, x1, y1, 0.25), _text(1.5, y1 + 4, "Phát hiện", anchor="start")]
    for a, b in pairwise(points):
        if (b.sta - a.sta) * across >= 11:
            sta, slope = (a.sta + b.sta) / 2, (b.elev - a.elev) / (b.sta - a.sta) * 100
            crest = min(y(elev(sta + d / across)) for d in (-5, 0, 5))
            frame.append(_text(x(sta), crest - 1.5, f"{'+' if slope > 0 else ''}{number(slope, 2)}%"))
    for bridge in bridges if ground is not None else ():
        marks += [_line(x(s.sta), y(elev(s.sta)), x(s.sta), y(ground), 0.5) for s in (*bridge.piers, *bridge.abutments)]
    for a, b, depth in decks:
        span = [a, *(s for s in grid if a < s < b), b]
        shape = [(x(s), y(elev(s))) for s in span] + [(x(s), y(elev(s) - depth)) for s in reversed(span)]
        marks.append(el("polygon", points=" ".join(f"{_c(p)},{_c(q)}" for p, q in shape), fill="#d0d0d0",
                        stroke="#111", stroke_width=0.2))
    for bridge in bridges:
        marks.append(_text(x((bridge.sta_from + bridge.sta_to) / 2), y0 + 3, f"Cầu {bridge.id[:20]}"))
    if ground is not None and bridges:
        marks.append(_line(x0, y(ground), x1, y(ground), 0.25, stroke_dasharray="2 1"))
    for no, v, a, b, mid, row in shown:
        base = y1 + 3.2 + row * 5
        for edge, sta in {a: v.sta_from, b: v.sta_to}.items():
            marks.append(_line(edge, y(elev(sta)), edge, base, 0.12, stroke_dasharray="0.8 0.8"))
        marks += [
            el("rect", x=_c(a), y=_c(base - 0.8), width=_c(max(b - a, 0.3)), height=1.6, fill="#777", data_bar=no),
            _badge(mid, base, no),
        ]
    drawing = _svg(height, "Trắc dọc và vị trí phát hiện", *grid_lines, *frame, *marks,
                   _path(((x(s), y(z)) for s, z in line), 0.55))
    caption = [f"Hình 2. Trắc dọc theo đường đỏ thiết kế, phóng đại đứng {number(exaggeration, 2)} lần."]
    if violations:
        caption.append(" Mỗi thanh xám nằm đúng lý trình đầu và cuối của phát hiện cùng số ở mục 3.")
    if ground is not None and bridges:
        caption.append(f" Nét đứt ngang là cao độ nền giả định {number(ground)} m do người khai báo cầu nhập.")
    if len(shown) < len(placed):
        caption.append(f" Còn {len(placed) - len(shown)} phát hiện không đủ chỗ vẽ, xem lý trình trong bảng.")
    return el("figure", drawing, el("figcaption", *caption))


def _drawn(draw: Callable[..., Html], *args: object) -> Html:
    try:
        return draw(*args)
    except (ValueError, IndexError) as exc:
        return el("p", f"Không vẽ được hình: {exc}")


# --- Nội dung ------------------------------------------------------------------------------------------------------


@dataclass
class ReportData:
    result: pipeline.Result
    revision: str
    file: index.RevisionItem | None
    run: index.RunItem | None  # lần chạy đã tạo ra kết quả đang đọc
    pending: index.RunItem | None  # lần chạy mới hơn trên cùng phiên bản, chưa có kết quả
    rules: list[Rule]
    rules_sha256: str | None  # của tệp luật đang có trên máy chủ
    legal: LegalCheck
    dossier: Dossier
    state: BridgeState
    bridges: list[Bridge]
    clearance: tuple[ClearanceRecord, bool] | None  # lần kiểm giao cắt gần nhất, còn khớp vị trí cầu không
    sight: tuple[SightRecord, bool] | None  # lần đo tầm nhìn gần nhất, còn khớp tuyến, cầu và trị số không
    created_at: datetime

    @property
    def run_sha256(self) -> str | None:
        return self.run.params.get("rules_sha256") if self.run else None

    def verified(self, rule_id: str) -> bool:
        """Chỉ tin `verified_by` khi tệp luật hiện tại đúng là tệp đã dùng lúc chạy."""
        same = self.run_sha256 is not None and self.run_sha256 == self.rules_sha256
        return same and any(r.id == rule_id and r.verified_by for r in self.rules)

    def gaps(self, outcome: RuleOutcome) -> list[str]:
        """Cảnh báo của nguồn nêu đích danh một luật: luật đó chạy mà thiếu lớp dữ liệu hoặc bỏ qua một phần."""
        return [w for w in self.result.model.source.warnings if w.startswith(outcome.rule_id + " ")]


def _header(d: ReportData) -> Html:
    road, file = d.result.model, d.file
    start, end = _route_range(road) if road.alignment.horizontal else (road.alignment.start_station,) * 2
    versions = f"{d.revision[:8]}, tải lên {when(file.created_at)}" if file else f"{d.revision[:8]} (chưa có trong chỉ mục)"
    sha = d.run_sha256 or "không ghi nhận"
    if d.run_sha256 and d.run_sha256 != d.rules_sha256:
        sha += ". Tệp luật trên máy chủ đã đổi sau lần chạy này; nên chạy lại kiểm tra."
    return join([
        el("h1", "Báo cáo kiểm tra sơ bộ"),
        el("p", road.project.name, class_="sub"),
        el("p", f"Lập lúc {when(d.created_at)} từ kết quả đã lưu, không chạy lại kiểm.", class_="note"),
        fields([
            ("Tệp nguồn", road.source.file),
            ("SHA-256 tệp nguồn", file.sha256 if file else "không ghi nhận"),
            ("Phiên bản bản vẽ", versions),
            ("Chạy kiểm lúc", when(d.run.finished_at) if d.run else "không ghi nhận"),
            ("Chế độ luật", "Chỉ luật đã xác minh" if d.result.mode == "verified" else "Minh họa (gồm luật chưa xác minh)"),
            ("SHA-256 bộ luật", sha),
            ("Loại đường, tốc độ", (f"{_ROAD_CLASS.get(road.project.road_class, road.project.road_class)}, "
                                   f"{road.project.design_speed_kmh} km/h, địa hình "
                                   f"{_TERRAIN.get(road.project.terrain, road.project.terrain).lower()}")),
            *([("Cấp đường đô thị", STREETS[road.project.street])] if road.project.street else []),
            *([("Loại mặt đường", SURFACES[road.project.surface])] if road.project.surface else []),
            ("Phạm vi, hệ tọa độ", f"{stations(start, end)} (dài {number(end - start, 1)} m), {road.project.crs}"),
        ]),
    ])


def _verdict(d: ReportData, violations: Sequence[Violation]) -> Html:
    applied = [o for o in d.result.outcomes if o.status != "not_applicable"]
    done = [o for o in applied if o.status in ("pass", "fail")]
    limited = [o for o in done if d.gaps(o)]
    lines: list[Child] = []
    if d.result.conclusion == "no_basis" or not done:
        title = "Chưa kiểm được: chưa có luật nào được đánh giá."
        lines.append("Báo cáo này không cho biết tuyến có phù hợp tiêu chuẩn hay không. Lý do của từng luật ở mục 4.")
    elif d.result.conclusion == "partial" or limited:
        title = "Mới kiểm được một phần, chưa thể kết luận cho cả tuyến."
    else:
        title = "Các luật áp dụng trong bộ luật này đều đã được đánh giá."
        lines.append("Nội dung ngoài bộ luật chưa được kiểm, xem mục 7.")
    if done:
        count = f"Đã chạy {len(done)}/{len(applied)} luật áp dụng"
        if limited:
            count += f", trong đó {len(limited)} luật thiếu một phần dữ liệu ({', '.join(o.rule_id for o in limited)})"
        lines.append(count + ".")
    if violations:
        lines.append(el("strong", f"Có {len(violations)} phát hiện cần xem xét, nêu ở mục 3."))
    else:
        lines.append(el("strong", "Không có phát hiện nào trong danh sách. Danh sách trống không có nghĩa là thiết kế đạt."))
    unverified = [o.rule_id for o in done if not d.verified(o.rule_id)]
    if done and len(unverified) == len(done):
        lines.append("Chưa luật nào được người có chuyên môn xác minh ngưỡng. Kết quả chỉ để minh họa, không dùng để "
                     "kết luận về hồ sơ.")
    elif unverified:
        lines.append(f"{len(unverified)} luật chưa được người có chuyên môn xác minh ngưỡng ({', '.join(unverified)}). "
                     "Kết quả của các luật này chỉ để minh họa.")
    if d.pending:
        status = {"failed": "đã thất bại", "cancelled": "đã bị hủy"}.get(d.pending.status, "chưa xong")
        lines.append(f"Có lần chạy mới hơn lúc {when(d.pending.created_at)} {status}. Báo cáo dùng kết quả trước đó.")
    return join([el("h2", "1. Kết luận sơ bộ"),
                 el("div", el("p", el("strong", title)), *(el("p", line) for line in lines), class_="verdict")])


def _basis(v: Violation) -> str:
    parts = [p for p in (v.citation.doc, v.citation.clause, v.citation.table) if p]
    return "; ".join(parts) or "Đối chiếu hình học, chưa có căn cứ điều khoản"


def _amounts(v: Violation) -> tuple[str, str]:
    if v.required.op == "=" or not v.measured.unit:
        return "Xem nội dung", "—"  # luật định tính (ranh giới, giao cắt), trị số chỉ là số đếm
    return (f"{number(v.measured.value)} {v.measured.unit}",
            f"{_OPS.get(v.required.op, v.required.op)} {number(v.required.value)} {v.required.unit}")


def _detail(v: Violation) -> str:
    """Diễn giải bỏ phần đã có ở cột khác hoặc ở lời dẫn của bảng."""
    return v.explanation.removeprefix(v.title + ". ").removesuffix(" Cảnh báo ngưỡng chưa xác minh.")


def _findings(violations: Sequence[Violation], notes: Sequence[Violation]) -> Html:
    parts = [el("h2", "3. Phát hiện")]
    if violations:
        rows = []
        for no, v in enumerate(violations, 1):
            name = [el("strong", f"{v.id} · {v.rule_id}"), el("br"), v.title, f" (mức {_SEVERITY[v.severity].lower()})"]
            if v.rule_id.startswith("G-"):
                name += [el("br"), _detail(v)]
            state = "Ngưỡng chưa xác minh" if v.confidence == "needs_review" else "Luật đã xác minh"
            rows.append((no, stations(v.sta_from, v.sta_to), join(name), *_amounts(v), _basis(v), state))
        parts += [
            table([("Số", "c-no"), ("Lý trình", "c-sta"), ("Mã và nội dung", None), ("Đo được", "c-val"),
                   ("Yêu cầu", "c-val"), ("Căn cứ", "c-doc"), ("Xác minh", "c-ver")], rows, number_first=True),
            el("p", "Kết quả đã lưu không kèm cách sửa. Thẻ “Phương án” của phần mềm tìm được một số phương án giảm phát hiện "
                    "để kỹ sư xem xét.", class_="note"),
        ]
    else:
        parts.append(el("p", "Không có phát hiện nào được ghi lại. Xem mục 4 để biết luật nào chưa kiểm được."))
    if notes:
        parts += [
            el("h3", f"Cảnh báo mức thông tin ({len(notes)})"),
            el("p", "Không tính vào số phát hiện và không đánh dấu trên hình. Luật của các cảnh báo này cần kỹ sư đối chiếu.",
               class_="note"),
            table([("Lý trình", "c-sta"), ("Luật", "c-rule"), ("Nội dung", None)],
                  ((stations(v.sta_from, v.sta_to), v.rule_id, _detail(v)) for v in notes)),
        ]
    return join(parts)


def _coverage(d: ReportData) -> Html:
    heading = el("h2", "4. Độ phủ của bộ luật")
    if not d.result.outcomes:
        return join([heading, el("p", "Kết quả này không lưu trạng thái từng luật. Hãy chạy lại kiểm tra.")])
    titles = {r.id: r.title for r in d.rules}
    rows = []
    for o in d.result.outcomes:
        gaps = d.gaps(o)
        status = "Kiểm chưa đầy đủ" if o.status == "pass" and gaps else _STATUS[o.status]
        rows.append((o.rule_id, titles.get(o.rule_id, "Không còn trong bộ luật hiện tại"), status, o.findings,
                     " ".join([o.reason, *gaps]).strip() or "—", "Đã xác minh" if d.verified(o.rule_id) else "Chưa"))
    return join([
        heading,
        el("p", "“Không thấy vi phạm” chỉ nói về đúng luật đó, với số liệu có trong bản vẽ. Tên luật mô tả lỗi mà luật tìm.",
           class_="note"),
        table([("Luật", "c-rule"), ("Luật tìm lỗi gì", None), ("Trạng thái", "c-st"), ("Số lần", "c-cnt"),
               ("Lý do, phần còn thiếu", None), ("Xác minh", "c-ver")], rows),
    ])


def _sight(d: ReportData) -> Html:
    title = el("h3", "Tầm nhìn dừng xe")
    if d.sight is None:
        return join([title, el("p", el("strong", "Chưa đo tầm nhìn."),
                               " Bấm Đo tầm nhìn ở cuối thẻ Kiểm tiêu chuẩn rồi lập lại báo cáo.")])
    record, current = d.sight
    if not current:
        return join([title, el("p", el("strong", "Tuyến, cầu hoặc trị số đã đổi sau lần đo tầm nhìn gần nhất"),
                               f" ({record.measured_by}, {when(record.measured_at)}), nên kết quả cũ không đưa vào đây. "
                               "Hãy đo lại rồi lập lại báo cáo.")])
    report, given = record.report, record.report.given
    profile, plan = report.profile, report.plan
    shortest = (f" Chỗ ngắn nhất thấy được {number(profile.available_min_m, 1)} m."
                if profile.status == "short" and profile.available_min_m is not None else "")
    parts = [title, fields([
        ("Người đo", f"{record.measured_by}, {when(record.measured_at)}"),
        ("Tầm nhìn yêu cầu", "Không có trị số" if report.required_m is None else
         f"{number(report.required_m)} m ở {report.speed_kmh} km/h ({report.source}"
         f"{'' if report.verified else ', chưa có kỹ sư duyệt'})"),
        ("Cao độ mắt và vật", "Không nhập, nên không đo được trên trắc dọc" if given.eye_m is None or given.object_m is None else
         f"Mắt {number(given.eye_m)} m, vật {number(given.object_m)} m, theo người đo nhập: {given.source}"),
        ("Trắc dọc", f"{_SIGHT[profile.status]}. {profile.reason}{shortest}"),
        ("Bình đồ", f"{_SIGHT[plan.status]}. {plan.reason}"),
    ])]

    def listing(heading: str, second: str, last: str, rows: list[tuple[Child, ...]]) -> None:
        if rows:
            parts.append(el("p", el("strong", heading)))
            parts.append(table([("Lý trình", None), (second, None), (last, "c-doc")], rows[:_MAX_STRETCHES]))
        if len(rows) > _MAX_STRETCHES:
            parts.append(el("p", f"Còn {len(rows) - _MAX_STRETCHES} dòng không in. Xem đủ trên màn hình."))

    listing("Vị trí người lái không thấy đủ xa", "Chiều đi", "Thấy được", [
        (stations(s.sta_from, s.sta_to), "Theo chiều tuyến" if s.direction == "forward" else "Ngược chiều tuyến",
         f"{number(s.available_m, 1)} m") for s in profile.stretches])
    listing("Lan can nằm trong phạm vi cần thông thoáng", "Phía", "Lấn vào", [
        (stations(s.sta_from, s.sta_to), _SIDE[s.side], f"{number(s.intrusion_m, 1)} m") for s in plan.stretches])
    listing("Nhà và vật cản nằm trong phạm vi cần thông thoáng", "Đối tượng", "Lấn vào", [
        (stations(s.sta_from, s.sta_to), f"{s.label} ({_SIDE[s.side].lower()}, {'bị che' if s.certain else 'có thể bị che'})",
         f"{number(s.intrusion_m, 1)} m") for s in plan.hiding])
    listing("Phạm vi cần giữ thông thoáng ngoài mép đường", "Phía", "Rộng tới", [
        (stations(s.sta_from, s.sta_to), _SIDE[s.side], f"{number(s.beyond_edge_m, 1)} m") for s in plan.clear_zones])
    return join([*parts, bullets(report.notes)])


def _legal(legal: LegalCheck) -> Html:
    parts = [
        el("h2", "5. Hiệu lực văn bản viện dẫn"),
        el("p", el("strong", legal.message), f" Tra tại ngày {legal.at_date:%d/%m/%Y}."),
        el("p", f"Chữ trong bản vẽ đọc từ: {legal.source}." if legal.source
                else "Dự án chưa có bản vẽ chứa chữ nên không có văn bản nào do hồ sơ viện dẫn."),
    ]
    columns = [("Văn bản", "c-doc"), ("Nhắc đến ở", None), ("Hiệu lực", "c-st"), ("Diễn giải", None)]
    for title, empty, items in (
        ("Văn bản ghi trong bản vẽ", "Không tìm thấy số hiệu văn bản nào trong bản vẽ.", legal.cited),
        ("Văn bản mà bộ luật dựa vào", "Không có luật nào áp dụng cho loại đường này nên không có văn bản nền.",
         legal.rule_basis),
    ):
        parts.append(el("h3", title))
        rows = []
        for r in items:
            places = "; ".join(r.places) + (f" và {r.place_count - len(r.places)} chỗ khác" if r.place_count > len(r.places) else "")
            current = f" Bản hiện hành: {r.current_key}." if r.current_key and r.current_key != r.key else ""
            rows.append((r.key, places, VALIDITY[r.status], r.message + current))
        parts.append(table(columns, rows) if rows else el("p", empty))
    return join([*parts, el("h3", "Phần pháp lý chưa kiểm"), bullets(legal.not_checked)])


def _dossier(dossier: Dossier) -> Html:
    title = el("h3", "Danh mục hồ sơ pháp lý")
    if dossier.version is None:
        return join([title, el("p", "Người dùng chưa khai loại dự án và chưa đánh dấu giấy tờ nào.")])
    rows = [
        (i.stage, i.title, NEED_TEXT[i.need], MARK_TEXT[i.state] + (f": {i.user_note}" if i.user_note else ""),
         "; ".join(f"{c.at}, {c.title} {c.doc}, trang {c.page}" for c in i.cites))
        for i in dossier.items if i.need != "not_applicable"
    ]
    columns = [("Giai đoạn", None), ("Giấy tờ, bước", None), ("Yêu cầu", None), ("Tình trạng", None), ("Căn cứ", None)]
    return join([
        title, el("p", el("strong", dossier.message)), bullets(dossier.warnings), table(columns, rows),
        el("p", "Chưa có căn cứ trong kho, có thể vẫn bắt buộc:"), bullets(dossier.no_basis),
    ])


def _grades(dossier: Dossier) -> Html:
    if dossier.grades is None:
        return join([])
    rows = [(g.name, g.grade_text, "; ".join(g.reasons), " ".join(g.notes), f"{g.at}, trang {', '.join(map(str, g.pages))}")
            for g in dossier.grades.items]
    return join([
        el("h3", "Cấp công trình tính từ mô hình"),
        el("p", f"Theo {dossier.grades.title} {dossier.grades.doc}. {dossier.grades.note}"),
        table([("Công trình", None), ("Cấp", None), ("Tính từ", None), ("Lưu ý", None), ("Căn cứ", None)], rows),
    ])


def _bridge_fields(bridge: Bridge, state: BridgeState) -> Html:
    record = state.declaration
    spans = "; ".join(
        f"nhịp {i}: {number(s.length)} m, {s.girder_type}, "
        + (f"cao {number(s.deck_depth)} m" if s.deck_depth else "không khai chiều cao")
        for i, s in enumerate(bridge.spans, 1)
    )
    low, high = extent(bridge)
    rows: list[tuple[str, Child]] = [
        ("Đoạn cầu", f"{stations(bridge.sta_from, bridge.sta_to)} (dài {number(bridge.sta_to - bridge.sta_from)} m)"),
        ("Nhịp", spans or "Không khai báo"),
        ("Trụ", "; ".join(f"{format_station(p.sta)}, {p.type}" for p in bridge.piers) or "Không khai báo"),
        ("Mố", "; ".join(f"{format_station(a.sta)}, {a.type}" for a in bridge.abutments) or "Không khai báo"),
        ("Cả cầu dẫn", stations(low, high) if bridge.approaches else "Không khai báo cầu dẫn"),
    ]
    if record:
        ground = record.form.ground_m
        rows += [
            ("Cao độ nền giả định", "Không khai báo" if ground is None else f"{number(ground)} m, coi như phẳng"),
            ("Người khai báo", (f"{record.declared_by}, {when(record.declared_at)}, trên tuyến {record.road_file} "
                               f"(phiên bản {record.road_revision[:8]})")),
        ]
    else:
        rows.append(("Người khai báo", "Không ghi nhận, cầu đến từ tệp mô hình tải lên"))
    return join([el("h3", f"Cầu {bridge.id}"), fields(rows)])


def _crossings(d: ReportData) -> Html:
    title = el("h3", "Giao cắt với hiện trạng")
    if d.clearance is None:
        return join([title, el("p", el("strong", "Chưa kiểm giao cắt cho cầu hiện tại."),
                               " Bấm Kiểm giao cắt ở thẻ Giao cắt rồi lập lại báo cáo.")])
    record, current = d.clearance
    if not current:
        return join([title, el("p", el("strong", "Cầu đã được đặt lại sau lần kiểm giao cắt gần nhất"),
                               f" ({record.checked_by}, {when(record.checked_at)}), nên kết quả cũ không đưa vào đây. "
                               "Hãy kiểm lại rồi lập lại báo cáo.")])
    request, report = record.request, record.report
    need = report.required_clearance
    counts, checked = report.counts, report.checked
    rows: list[tuple[str, Child]] = [
        ("Người kiểm", f"{record.checked_by}, {when(record.checked_at)}"),
        ("Đã xét", (f"{checked['building']} nhà, {checked['road']} đường trong gói hiện trạng và {checked['user']} vật cản tự khai"
                   if request.use_site else f"{checked['user']} vật cản tự khai, không dùng gói hiện trạng")),
        ("Cao độ nền giả định", "Không nhập" if request.ground_m is None else f"{number(request.ground_m)} m, coi như phẳng"),
        ("Khoảng hở yêu cầu", (f"{number(need.value_m)} m, theo người kiểm nhập: {need.source}" if need
                              else "Không nhập, nên không so khoảng hở với yêu cầu nào")),
        ("Kết quả", (f"{counts['intersects']} giao nhau, {counts['insufficient_data']} thiếu dữ liệu, "
                    f"{counts['no_intersection']} không giao")),
    ]
    parts = [title, fields(rows), el("p", report.disclaimer, class_="note")]
    findings = report.findings  # đã xếp chỗ giao nhau lên đầu
    if findings:
        def metres(value: float | None, unit: str) -> str:
            return "Chưa đo được" if value is None else f"{number(value, 2)} {unit}"

        def gap(f: ClearanceFinding) -> str:
            compared = "" if need is None else {None: ", chưa so được", True: ", thấp hơn yêu cầu", False: ", không thấp hơn yêu cầu"}[
                f.below_required]
            return metres(f.vertical_gap_m, "m") + compared

        parts.append(table(
            [("Đối tượng", None), ("Bộ phận cầu", "c-st"), ("Kết quả", "c-sta"), ("Khoảng hở đứng", "c-doc"), ("Thể tích giao", "c-sta")],
            ((f"{f.label} ({_OBSTRUCTION[f.kind]})", f.part_id, _CROSSING[f.geometric_result], gap(f), metres(f.overlap_m3, "m³"))
             for f in findings[:_MAX_CROSSINGS]),
        ))
        if len(findings) > _MAX_CROSSINGS:
            parts.append(el("p", f"Còn {len(findings) - _MAX_CROSSINGS} dòng không in. Xem đủ trên màn hình."))
    else:
        parts.append(el("p", "Không có đối tượng đã xét nào nằm dưới hoặc trên mặt bằng cầu."))
    if report.warnings:
        parts.append(bullets(report.warnings))
    return join(parts)


def _structures(d: ReportData) -> Html:
    parts = [el("h2", "6. Cầu và giao cắt")]
    if d.state.note:
        parts.append(el("p", el("strong", d.state.note), " Cầu không được vẽ trên hình của báo cáo này."))
    if d.bridges:
        parts += [_bridge_fields(b, d.state) for b in d.bridges]
        parts.append(el("p", "Cầu chỉ là hình khối theo số khai báo. Chưa tính kết cấu, chưa kiểm khả năng chịu lực.",
                        class_="note"))
    else:
        parts.append(el("p", "Dự án chưa khai báo cầu."))
    return join([*parts, _crossings(d)])


def _assumptions(d: ReportData) -> Html:
    warnings = list(dict.fromkeys(d.result.model.source.warnings))
    return join([
        el("h2", "7. Giả định, cảnh báo và giới hạn"),
        el("h3", "Cảnh báo khi đọc và xử lý bản vẽ"),
        bullets(warnings) if warnings else el("p", "Không có cảnh báo nào được ghi lại."),
        el("h3", "Giới hạn của báo cáo"),
        bullets(_LIMITS),
    ])


def _signature() -> Html:
    rows = [("Họ và tên", None), ("Đơn vị", None), ("Số chứng chỉ hành nghề", None), ("Nhận xét", "tall"), ("Ngày", None),
            ("Chữ ký", "tall")]
    return el(
        "section",
        el("h2", "8. Kỹ sư kiểm tra"),
        el("p", "Để trống cho người kiểm tra ghi tay. Phần mềm không điền thay.", class_="note"),
        el("table", el("tbody", *(el("tr", el("th", name, scope="row"), el("td"), class_=css) for name, css in rows))),
        class_="sign",
    )


def build_report_html(d: ReportData) -> str:
    road = d.result.model
    violations = d.result.visible(False)
    notes = [v for v in d.result.violations if v.severity == "info"]
    # Cầu của phiên bản tuyến khác hoặc không rõ tuyến thì chỉ liệt kê, không vẽ lên tuyến này.
    drawn = d.bridges if d.state.declaration and not d.state.road_changed else []
    ground = d.state.declaration.form.ground_m if d.state.declaration else None
    body = el(
        "body",
        el("p", "Nhấn Ctrl+P rồi chọn “Lưu dưới dạng PDF”, khổ A4, tỉ lệ 100% để lưu hoặc in. Dòng này không hiện khi in.",
           class_="hint"),
        el(
            "main",
            _header(d),
            _verdict(d, violations),
            el("h2", "2. Vị trí trên tuyến"),
            _drawn(plan_figure, road, violations, drawn),
            _drawn(profile_figure, road, violations, drawn, ground),
            _findings(violations, notes),
            _coverage(d), _sight(d),
            _legal(d.legal),
            _grades(d.dossier), _dossier(d.dossier),
            _structures(d),
            _assumptions(d),
            _signature(),
        ),
    )
    head = el(
        "head",
        el("meta", charset="utf-8"),
        # Trang được mở từ blob nên không còn header của máy chủ, phải khai chính sách ngay trong tệp.
        el("meta", http_equiv="Content-Security-Policy", content=_POLICY),
        el("meta", name="viewport", content="width=device-width, initial-scale=1"),
        el("title", f"Báo cáo kiểm tra sơ bộ - {road.project.name}"),
        el("style", Html(_CSS)),
    )
    return "<!doctype html>\n" + el("html", head, body, lang="vi")


def collect(db: Session, settings: Settings, key: str, at: date) -> ReportData:
    """Đọc mọi thứ của phiên bản hiện hành. FileNotFoundError khi chưa có dự án, bản vẽ hoặc kết quả."""
    local = pipeline.LocalStorage(settings.data_dir / "drawing")
    revision = pipeline.current(local, key)
    result = pipeline.Result.model_validate_json(local.read(f"{key}/{revision}/result.json"))
    road_class = result.model.project.road_class
    runs = [r for r in index.list_runs(db, key) or [] if r.revision_id == revision]
    finished = [r for r in runs if r.conclusion and r.finished_at]
    run = max(finished, key=lambda r: r.finished_at) if finished else None
    state = get_bridge(key, settings)
    infra = infra_store.load(local, key) if state.bridges else None
    return ReportData(
        result=result,
        revision=revision,
        file=next((r for r in index.list_revisions(db, key) or [] if r.id == revision), None),
        run=run,
        pending=next((r for r in runs if run and r.id > run.id and not r.conclusion), None),
        rules=load_rules(rules_path(road_class), allow_unverified=True),
        rules_sha256=index.rules_sha256(rules_path(road_class)),
        legal=project_legal(db, settings, key, at),
        dossier=project_dossier(settings, key, at),
        state=state,
        bridges=[s for s in infra.structures if isinstance(s, Bridge)] if infra else [],
        clearance=infra_store.last_clearance(local, key) if state.bridges else None,
        sight=last_sight(local, key),
        created_at=utcnow(),
    )


@router.get(
    "/projects/{id}/report.html",
    dependencies=[Depends(require_role("viewer"))],
    response_class=Response,
    responses={200: {"content": {"text/html": {"schema": {"type": "string"}}}}},
)
def get_report_html(
    id: str, settings: Annotated[Settings, Depends(get_settings)], db: Annotated[Session, Depends(get_db)]
) -> Response:
    """Báo cáo kiểm tra sơ bộ để in A4. Chỉ đọc kết quả đã lưu của phiên bản hiện hành."""
    try:
        pipeline.project_for(pipeline.LocalStorage(settings.data_dir / "drawing"), id)
    except FileNotFoundError:
        raise HTTPException(404, "Không tìm thấy dự án.") from None
    try:
        data = collect(db, settings, id, date.today())
    except FileNotFoundError:
        raise HTTPException(409, "Chưa có kết quả xử lý bản vẽ.") from None
    return Response(build_report_html(data), media_type="text/html; charset=utf-8", headers=HEADERS)
