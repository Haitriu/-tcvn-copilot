"""Đọc bình đồ tuyến từ PDF dạng vector thành ứng viên tim tuyến chờ người xác nhận.

Chỉ đọc đường vector (`page.get_drawings()`) và chữ có sẵn trong PDF (`get_text("dict")`). Không OCR,
không đoán. Trang chỉ có hình (bản quét, ảnh chụp) thì người dùng chạm lên nét, `raster.py` dò theo. Thiếu tỉ lệ thì không ra số mét, PDF không có gốc tọa độ dự án nên tọa độ mét chỉ là
tọa độ cục bộ theo trang (gốc tại đầu ứng viên, trục y hướng lên mép trên trang, không phải hướng Bắc).

Tệp PDF nhỏ vẫn có thể nở thành hàng triệu nét (nét lặp, Form XObject lồng nhau, luồng nén), nên việc đọc
chạy trong tiến trình con có hạn thời gian và bộ nhớ: tệp xấu bị từ chối, máy chủ không bị treo theo.

Mọi ngưỡng ở đây (dung sai khớp, dung sai nối nét, khoảng cách gán nhãn, dung sai lệch bán kính) là
tham số hình học của bộ đọc, giả định minh họa, chưa duyệt. Không phải ngưỡng tiêu chuẩn TCVN.
"""

import hashlib
import itertools
import json
import logging
import os
import re
import subprocess
import sys
import threading
import unicodedata
from collections import defaultdict
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from math import atan2, degrees, dist, floor, hypot, isfinite, radians, remainder, tau
from typing import Literal

import numpy as np
import pymupdf
import shapely
from app.drawing.models import Alignment, Arc, Horizontal, Line, Project, Source
from app.drawing.parsers.raster import MAX_SIDE, RasterTraceError, trace_ink
from app.drawing.parsers.tangent_fit import TooHard, fit_tangent
from app.drawing.viet_fonts import decode, encoding_of, page_text
from app.infra.models import AlignmentEntry, InfraModel, InfraProject, Provenance
from pydantic import BaseModel
from scipy.spatial import cKDTree
from shapely.geometry import LineString as ShapelyLine
from shapely.geometry import Point as ShapelyPoint

try:
    import resource
except ImportError:  # Windows: chỉ còn hạn thời gian
    resource = None  # type: ignore[assignment]

_log = logging.getLogger(__name__)

# 1 pt = 1/72 inch = 0,3527777 mm trên giấy.
PT_TO_PAPER_M = 0.0254 / 72
_MAX_ITEMS = 200_000
_MAX_CANDIDATES = 5
_MAX_CHAIN_ITEMS = 5_000  # giới hạn thời gian khớp tham lam O(n²) trên một chuỗi
_READ_SECONDS = 10  # hạn đọc một tệp, tính cả khởi động tiến trình con
_READ_MEMORY = 450 * 1024**2  # byte dữ liệu của tiến trình con, chưa kể chính tệp PDF
_READ_SLOTS = threading.BoundedSemaphore(2)  # số tệp đọc cùng lúc trong một tiến trình máy chủ
_TOO_HEAVY = (
    f"PDF quá nặng để đọc (quá {_READ_SECONDS} giây hoặc quá {_READ_MEMORY // 1024**2} MB bộ nhớ). "
    "Hãy chọn đúng trang bình đồ, hoặc xuất riêng lớp tim tuyến ra PDF rồi tải lại."
)

#: Bộ đọc bảng số gặp trang chỉ có hình thì báo câu này, nơi gọi sẽ thử đọc chữ trong ảnh.
SCANNED_PAGE = "Trang này là bản quét, không có chữ để đọc."
SCANNED_PAGES = "Tệp là bản quét nhiều trang. Hãy chọn đúng trang cần đọc."

LOCAL_FRAME_WARNING = (
    "PDF không có gốc tọa độ dự án và hướng Bắc: tọa độ mét chỉ là cục bộ theo trang "
    "(gốc tại đầu ứng viên, trục y theo mép trên trang). Cần đặt bằng điểm neo trước khi dùng."
)
UNCONFIRMED_WARNING = (
    "Kết quả là ứng viên chưa xác nhận: người dùng phải kiểm tra và xác nhận trước khi chạy kiểm tra."
)

type XY = tuple[float, float]
type BBox = tuple[float, float, float, float]
type Selection = Literal["layer", "style", "longest", "trace"]


class PdfPlanError(ValueError):
    """PDF không đọc được hoặc tham số không hợp lệ."""

    def __init__(
        self, message: str, stakes: list[tuple[float | None, float | None]] | None = None, hints: list[dict] | None = None
    ) -> None:
        super().__init__(message)
        #: Bảng trắc dọc đọc được tới lúc báo lỗi (lý trình, cao độ), None ở số không đọc được. Để người dùng sửa.
        self.stakes = stakes
        #: Chỗ đáng ngờ trong bảng đó, xem `stake_hints.StakeHint`.
        self.hints = hints or []


class PdfBusyError(PdfPlanError):
    """Máy chủ đang đọc đủ số tệp cho phép; tệp gửi lên không có lỗi."""


class PdfLabel(BaseModel):
    kind: Literal["station", "radius", "scale"]
    text: str
    value: float  # station: mét theo nhãn; radius: mét theo nhãn; scale: mẫu số tỉ lệ
    bbox: BBox  # pt, gốc góc dưới trái trang, trục y lên
    distance_pt: float | None = None  # khoảng cách tới ứng viên chính
    along_m: float | None = None  # vị trí chiếu lên ứng viên chính, tính từ đầu ứng viên
    element_index: int | None = None  # nhãn bán kính: chỉ số cung được gán


class PdfElement(BaseModel):
    type: Literal["line", "arc"]
    start_pt: XY
    end_pt: XY
    length_pt: float
    radius_pt: float | None = None
    center_pt: XY | None = None
    dir: Literal["left", "right"] | None = None
    max_residual_pt: float
    sta_start_m: float | None = None  # từ đầu ứng viên, chưa gắn lý trình bản vẽ
    length_m: float | None = None
    radius_m: float | None = None
    label_radius_m: float | None = None
    radius_deviation_pct: float | None = None


class PdfCandidate(BaseModel):
    id: str
    selection: Selection
    layer: str | None
    color: str | None
    width: float | None
    length_pt: float
    length_m: float | None
    reversed: bool  # đã đảo chiều để lý trình nhãn tăng dần
    bbox: BBox
    points_pt: list[XY]
    points_local_m: list[XY] | None
    elements: list[PdfElement]


class PdfStart(BaseModel):
    """Lý trình ở đầu ứng viên chính, suy từ các nhãn Km ghi cạnh tuyến."""

    chainage_m: float
    tolerance_m: float  # chữ thường đặt lệch khỏi cọc, nên chỉ biết gần đúng


class PdfPlanResult(BaseModel):
    status: Literal["ok", "needs_ocr", "no_vector", "no_candidate"]
    file_sha256: str
    page: int | None
    page_count: int
    scale_denominator: float | None
    scale_source: Literal["text", "parameter"] | None
    meters_per_pt: float | None
    candidates: list[PdfCandidate]
    labels: list[PdfLabel]
    warnings: list[str]
    page_size_pt: XY | None = None
    start: PdfStart | None = None  # None khi không đủ nhãn, hoặc các nhãn không khớp nhau
    fit_tolerance_pt: float | None = None  # dung sai đã dùng; dò trên hình không mịn hơn điểm ảnh
    unsized_image: bool = False  # ảnh không cho biết khổ giấy, nên tỉ lệ in trên bản vẽ không đổi ra mét được
    confirmed: Literal[False] = False


@dataclass
class _Item:
    kind: Literal["l", "c"]
    points: np.ndarray  # (n, 2), y lên
    path: int

    def reversed(self) -> "_Item":
        return _Item(self.kind, self.points[::-1].copy(), self.path)


@dataclass
class _Path:
    layer: str
    color: str | None
    width: float | None
    items: list[_Item]


_LABEL_SHIFT_PT = 40  # nhãn Km đặt lệch dọc tuyến tới cỡ này (khoảng 14 mm trên giấy) vẫn coi là khớp
_PLAN_TITLE = re.compile(r"\bBINH\s+DO\b|\bMAT\s+BANG\b|\b(?:SITE|LAYOUT|ALIGNMENT)\s+PLAN\b|\bPLAN\s+VIEW\b")
_OTHER_TITLE = re.compile(
    r"\bTRAC\s+(?:DOC|NGANG)\b|\bMAT\s+CAT\b|\bMUC\s+LUC\b|\bDANH\s+MUC\b|\bPROFILE\b|\bCROSS[\s-]+SECTION|\bCAO\s+DO\s+THIET\s+KE\b"
)


def _plain(text: str) -> str:
    """Bỏ dấu tiếng Việt và viết hoa để so khớp từ khóa."""
    text = unicodedata.normalize("NFD", text).replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in text if unicodedata.category(c) != "Mn").upper()


def _hex(color: tuple[float, ...] | None) -> str | None:
    if not color or len(color) != 3:
        return None
    return "#" + "".join(f"{round(max(0.0, min(1.0, c)) * 255):02x}" for c in color)


def _parse_hex(value: str) -> tuple[int, int, int]:
    match = re.fullmatch(r"#?([0-9a-fA-F]{6})", value.strip())
    if not match:
        raise PdfPlanError("Màu phải ở dạng #rrggbb.")
    h = match.group(1)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _bezier(p0: XY, p1: XY, p2: XY, p3: XY, samples: int) -> np.ndarray:
    t = np.linspace(0, 1, samples + 1)[:, None]
    a, b, c, d = (np.array(p) for p in (p0, p1, p2, p3))
    return (1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t**2 * c + t**3 * d


def _merge_short(items: list[_Item], min_len: float) -> list[_Item]:
    """Gộp dây cung ngắn hơn dung sai nối vào nét thẳng liền kề, nếu không phép nối sẽ dồn hai đầu
    của chúng vào cùng một nút. Nét ngắn còn sót (đứng riêng) bị bỏ."""

    def joinable(a: _Item, b: _Item) -> bool:
        return a.kind == b.kind == "l" and hypot(*(a.points[-1] - b.points[0])) <= 1e-9

    out: list[_Item] = []
    for item in items:
        if out and joinable(out[-1], item) and _length(out[-1].points) < min_len:
            out[-1] = _Item("l", np.array([out[-1].points[0], item.points[-1]]), item.path)
        else:
            out.append(item)
    if len(out) > 1 and joinable(out[-2], out[-1]) and _length(out[-1].points) < min_len:
        out[-2:] = [_Item("l", np.array([out[-2].points[0], out[-1].points[-1]]), out[-1].path)]
    return [it for it in out if it.kind != "l" or _length(it.points) >= min_len]


def _each_drawing(page: pymupdf.Page, visit: Callable[[dict], None]) -> None:
    """Như `get_drawings()` nhưng đưa từng nét một, không dựng cả danh sách trong bộ nhớ."""
    errors: list[Exception] = []

    def call(drawing: dict) -> None:
        if not errors:
            try:
                visit(drawing)
            except Exception as exc:  # noqa: BLE001 - pymupdf nuốt lỗi của callback, giữ lại để báo sau
                errors.append(exc)

    page.get_cdrawings(extended=True, callback=call)
    if errors:
        raise errors[0]


def _up_rect(rect: pymupdf.Rect, up: Callable[[XY], XY]) -> BBox:
    (x0, y1), (x1, y0) = up((rect.x0, rect.y0)), up((rect.x1, rect.y1))
    return x0 - 0.01, y0 - 0.01, x1 + 0.01, y1 + 0.01


def _within(items: list[_Item], window: BBox) -> list[_Item]:
    """Phần nét nằm trong khung cắt của trang; phần ngoài khung không hiện lên giấy."""
    low, high = np.array(window[:2]), np.array(window[2:])
    out: list[_Item] = []
    for item in items:
        if np.all(item.points >= low) and np.all(item.points <= high):
            out.append(item)
            continue
        if np.any(item.points.max(axis=0) < low) or np.any(item.points.min(axis=0) > high):
            continue
        for a, b in itertools.pairwise(item.points):
            step = b - a
            with np.errstate(divide="ignore", invalid="ignore"):
                first, last = (low - a) / step, (high - a) / step
            # Đoạn song song với cạnh khung: nằm trong thì không giới hạn, nằm ngoài thì bỏ.
            still = step == 0
            if np.any(still & ((a < low) | (a > high))):
                continue
            first, last = np.where(still, -np.inf, first), np.where(still, np.inf, last)
            start = max(0.0, float(np.minimum(first, last).max()))
            end = min(1.0, float(np.maximum(first, last).min()))
            if start < end:
                out.append(_Item("l", np.array([a + start * step, a + end * step]), item.path))
    return out


def _paths(page: pymupdf.Page, samples: int, min_len: float) -> list[_Path]:
    height = page.rect.height
    x0, y0 = page.rect.x0, page.rect.y0

    def up(p: XY) -> XY:
        return (p[0] - x0, height - (p[1] - y0))

    result: list[_Path] = []
    seen: set[tuple] = set()
    count = 0

    frames: list[tuple[int, pymupdf.Rect]] = []  # khung cắt đang có hiệu lực, theo cấp lồng nhau
    paper = page.rect * page.derotation_matrix  # nét vẽ theo tọa độ trang chưa xoay
    dark = False
    white: list[_Path] = []

    def visit(drawing: dict) -> None:
        nonlocal count, dark
        level = drawing.get("level", 0)
        while frames and frames[-1][0] >= level:
            frames.pop()
        if drawing.get("type") == "clip":
            frames.append((level, pymupdf.Rect(drawing["scissor"])))
            return
        fill = drawing.get("fill")
        if fill and max(fill) < 0.4 and abs(pymupdf.Rect(drawing["rect"]) & paper) > 0.5 * abs(paper):
            dark = True
        if "s" not in (drawing.get("type") or ""):
            return  # chỉ lấy nét vẽ, bỏ vùng tô
        style = tuple(drawing.get(name) for name in ("layer", "color", "width", "closePath"))
        key = (style, tuple(drawing["items"]))
        if key in seen:
            return  # nét vẽ đè lên chính nó
        seen.add(key)
        items: list[_Item] = []
        for raw in drawing["items"]:
            if raw[0] == "l":
                ends = up(raw[1]), up(raw[2])
                if ends[0] == ends[1]:
                    continue
                pts = np.array(ends)
                kind = "l"
            elif raw[0] == "c":
                pts = _bezier(*(up(p) for p in raw[1:5]), samples)
                kind = "c"
            else:
                continue  # hình chữ nhật, tứ giác: không phải tim tuyến
            if not isfinite(pts.sum()):
                continue
            items.append(_Item(kind, pts, len(result)))
        if drawing.get("closePath") and items:
            first, last = items[0].points[0], items[-1].points[-1]
            if hypot(*(first - last)) > 0:
                items.append(_Item("l", np.array([last, first]), len(result)))
        window = pymupdf.Rect(paper)
        for _, frame in frames:
            window &= frame
        items = _within(items, _up_rect(window, up))
        items = _merge_short(items, min_len)
        count += len(items)
        if count > _MAX_ITEMS:
            raise PdfPlanError("Trang có quá nhiều nét vector để đọc.")
        if items:
            width = drawing.get("width")
            result.append(
                _Path(
                    layer=drawing.get("layer") or "",
                    color=_hex(drawing.get("color")),
                    width=float(width) if width is not None else None,
                    items=items,
                )
            )
            if min(drawing.get("color") or (0,)) > 0.98:
                white.append(result[-1])

    _each_drawing(page, visit)
    if not dark:  # nét trắng trên giấy trắng: người xem không thấy
        for path in white:
            path.items = []
    return result


def _distinct(items: list[_Item]) -> list[_Item]:
    """Bỏ nét trùng nhau, kể cả vẽ ngược chiều: nét trùng làm nút nối thành ngã ba giả."""
    seen: dict[tuple, _Item] = {}
    for item in items:
        points = item.points.round(3).tolist()
        seen.setdefault((item.kind, *map(tuple, min(points, points[::-1]))), item)
    return list(seen.values())


def _chains(items: list[_Item], tol: float) -> list[list[_Item]]:
    """Nối các nét có đầu mút trùng nhau (trong dung sai) thành chuỗi không phân nhánh."""
    grid: dict[tuple[int, int], list[tuple[int, list[float]]]] = defaultdict(list)
    node_of: list[int] = []
    nodes = 0
    for item in items:
        for p in (item.points[0].tolist(), item.points[-1].tolist()):
            gx, gy = floor(p[0] / tol), floor(p[1] / tol)
            found = None
            for u in range(gx - 1, gx + 2):
                for v in range(gy - 1, gy + 2):
                    for node, q in grid.get((u, v), ()):
                        if dist(p, q) <= tol:
                            found = node
                            break
            if found is None:
                found = nodes
                nodes += 1
                grid[gx, gy].append((found, p))
            node_of.append(found)
    adjacency: dict[int, list[int]] = defaultdict(list)  # nút -> đầu mút (2*i + j)
    for end, node in enumerate(node_of):
        adjacency[node].append(end)
    after = _straight_through(items, adjacency)
    used = [False] * len(items)

    def walk(end: int) -> list[_Item]:
        chain = []
        while True:
            i = end // 2
            if used[i]:
                break
            used[i] = True
            chain.append(items[i] if end % 2 == 0 else items[i].reversed())
            nxt = after.get(end ^ 1)
            if nxt is None or used[nxt // 2]:
                break
            end = nxt
        return chain

    chains = []
    for end in range(2 * len(items)):
        if end not in after and not used[end // 2]:
            chains.append(walk(end))
    for i in range(len(items)):  # còn lại là vòng kín
        if not used[i]:
            chains.append(walk(2 * i))
    return chains


def _straight_through(items: list[_Item], adjacency: dict[int, list[int]]) -> dict[int, int]:
    """Đầu mút nào nối tiếp đầu mút nào. Nút có vạch cọc hay nét cắt ngang thì đi tiếp theo hướng thẳng, nếu chỉ có một."""

    def leaving(end: int) -> np.ndarray:
        points = items[end // 2].points if end % 2 == 0 else items[end // 2].points[::-1]
        way = points[1] - points[0]
        return way / max(float(np.hypot(*way)), 1e-12)

    after: dict[int, int] = {}
    for ends in adjacency.values():
        if len(ends) == 2:
            if leaving(ends[0]) @ leaving(ends[1]) > 0.99:
                continue  # hai nét chồng lên nhau cùng xuất phát từ đây, không phải một tuyến quay đầu
            after[ends[0]], after[ends[1]] = ends[1], ends[0]
        elif 2 < len(ends) <= 8:
            ways = np.array([leaving(e) for e in ends])
            bend = np.degrees(np.arccos(np.clip(-ways @ ways.T, -1, 1)))
            np.fill_diagonal(bend, 180)
            for i, row in enumerate(bend):
                j = int(np.argmin(row))
                clear = np.partition(row, 1)[1] - row[j] >= 25 and np.partition(bend[j], 1)[1] - row[j] >= 25
                if row[j] <= 20 and int(np.argmin(bend[j])) == i and clear and ends[i] // 2 != ends[j] // 2:
                    after[ends[i]] = ends[j]
    return after


_MOST_GAP = 12.0  # điểm giấy, chỗ hở lớn nhất giữa hai mảnh của nét chấm gạch


def _bridged(chains: list[list[_Item]], paths: list[_Path], tol: float) -> tuple[list[list[_Item]], int]:
    """Nối các mảnh cùng lớp, màu, bề dày nằm thẳng hàng nhau qua chỗ hở ngắn. Có hai cách nối thì không nối."""
    if not 1 < len(chains) <= 20_000:
        return chains, 0
    lines = [_polyline(c) for c in chains]
    styles = [_style(paths, c) for c in chains]
    tips, ways = [], []
    for line in lines:
        for one in (line, line[::-1]):  # đầu mút 2*i là điểm đầu, 2*i+1 là điểm cuối; hướng đi ra khỏi mảnh
            inner = one[min(len(one) - 1, 1)]
            way = one[0] - inner
            size = float(np.hypot(*way))
            tips.append(one[0])
            ways.append(way / size if size > 1 else np.zeros(2))  # chấm quá ngắn không cho biết hướng
    at = np.array(tips)
    options: dict[int, list[int]] = defaultdict(list)
    for a, b in cKDTree(at).query_pairs(_MOST_GAP):
        if a // 2 == b // 2 or styles[a // 2] != styles[b // 2]:
            continue
        gap = at[b] - at[a]
        size = float(np.hypot(*gap))
        slack = max(tol, 0.15 * size)
        known = [w for w in (ways[a], -ways[b]) if w.any()]
        if known and all(w @ gap >= -tol and abs(w[0] * gap[1] - w[1] * gap[0]) <= slack for w in known) and (
            len(known) == 1 or known[0] @ known[1] > 0.96
        ):
            options[a].append(b)
            options[b].append(a)

    def nearest(end: int) -> int | None:
        found = sorted((float(np.hypot(*(at[o] - at[end]))), o) for o in options[end])
        if not found or (len(found) > 1 and found[1][0] - found[0][0] < 0.5):
            return None
        return found[0][1]

    after = {end: other for end in list(options) if (other := nearest(end)) is not None and nearest(other) == end}
    used = [False] * len(chains)
    out: list[list[_Item]] = []
    joined = 0
    for first in [e for e in range(2 * len(chains)) if e not in after] + list(range(2 * len(chains))):
        end, whole = first, []
        while not used[end // 2]:
            used[end // 2] = True
            piece = chains[end // 2]
            piece = piece if end % 2 == 0 else [it.reversed() for it in reversed(piece)]
            if whole and (gap := np.vstack([whole[-1].points[-1], piece[0].points[0]]))[0].tolist() != gap[1].tolist():
                whole.append(_Item("l", gap, piece[0].path))
                joined += 1
            whole += piece
            if (end ^ 1) not in after:
                break
            end = after[end ^ 1]
        if whole:
            out.append(whole)
    return out, joined


def _run_points(chain: list[_Item], i: int, j: int) -> np.ndarray:
    parts = [chain[i].points] + [chain[k].points[1:] for k in range(i + 1, j + 1)]
    return np.vstack(parts)


def _length(points: np.ndarray) -> float:
    if len(points) == 2:  # phần lớn là nét thẳng, tính thẳng nhanh hơn numpy nhiều lần
        return dist(*points.tolist())
    return float(np.sum(np.hypot(*np.diff(points, axis=0).T)))


def _fit_circle(points: np.ndarray) -> tuple[np.ndarray, float] | None:
    mean = points.mean(axis=0)
    p = points - mean
    a = np.column_stack([2 * p, np.ones(len(p))])
    b = (p**2).sum(axis=1)
    try:
        (cx, cy, c), *_ = np.linalg.lstsq(a, b, rcond=None)
    except np.linalg.LinAlgError:
        return None
    r2 = c + cx**2 + cy**2
    if not isfinite(r2) or r2 <= 0:
        return None
    center, radius = np.array([cx, cy]), float(np.sqrt(r2))
    # Vài bước Gauss-Newton theo sai số hình học để bỏ thiên lệch của nghiệm đại số.
    for _ in range(5):
        d = p - center
        dist = np.hypot(*d.T)
        if np.any(dist == 0):
            return None
        jac = np.column_stack([-d / dist[:, None], -np.ones(len(p))])
        step, *_ = np.linalg.lstsq(jac, -(dist - radius), rcond=None)
        center, radius = center + step[:2], radius + float(step[2])
    if not isfinite(radius) or radius <= 0:
        return None
    return center + mean, radius


def _fit(chain: list[_Item], i: int, j: int, tol: float) -> tuple[PdfElement, np.ndarray] | None:
    pts = _run_points(chain, i, j)
    start, end = pts[0], pts[-1]
    chord = end - start
    size = hypot(*chord)
    if size > 0:
        normal = np.array([-chord[1], chord[0]]) / size
        offsets = (pts - start) @ normal
        along = (pts - start) @ (chord / size)
        if np.max(np.abs(offsets)) <= tol and np.all(np.diff(along) >= -tol):
            element = PdfElement(
                type="line",
                start_pt=tuple(start),
                end_pt=tuple(end),
                length_pt=size,
                max_residual_pt=float(np.max(np.abs(offsets))),
            )
            return element, pts
    # Cung từ nét thẳng cần ít nhất ba dây cung, vì ba điểm luôn nằm trên một đường tròn.
    if all(chain[k].kind == "l" for k in range(i, j + 1)) and j - i < 2:
        return None
    if len(pts) < 3:
        return None
    fitted = _fit_circle(pts)
    if fitted is None:
        return None
    center, radius = fitted
    # Trung điểm dây cung cũng phải sát đường tròn (độ võng), nếu không một đoạn thẳng dài
    # cùng vài dây cung sẽ khớp nhầm thành một cung bán kính lớn.
    mids = [chain[k].points.mean(axis=0) for k in range(i, j + 1) if chain[k].kind == "l"]
    probe = np.vstack([pts, *mids]) if mids else pts
    residual = float(np.max(np.abs(np.hypot(*(probe - center).T) - radius)))
    if residual > tol or radius > 1e7:
        return None
    angles = np.arctan2(pts[:, 1] - center[1], pts[:, 0] - center[0])
    steps = np.array([remainder(b - a, tau) for a, b in itertools.pairwise(angles)])
    steps = steps[np.abs(steps) > 1e-12]
    if not len(steps) or not (np.all(steps > 0) or np.all(steps < 0)):
        return None
    sweep = float(np.sum(steps))
    if abs(sweep) >= tau:
        return None
    element = PdfElement(
        type="arc",
        start_pt=tuple(start),
        end_pt=tuple(end),
        length_pt=radius * abs(sweep),
        radius_pt=radius,
        center_pt=(float(center[0]), float(center[1])),
        dir="left" if sweep > 0 else "right",
        max_residual_pt=residual,
    )
    return element, pts


def _segment(chain: list[_Item], tol: float, warnings: list[str]) -> list[tuple[PdfElement, np.ndarray]]:
    """Tách chuỗi thành đoạn thẳng và cung tròn, tham lam theo từng nét gốc, rồi chỉnh ranh giới."""
    chain = list(chain)
    runs: list[list[int]] = []  # [i, j] chỉ số nét đầu, cuối của mỗi yếu tố
    i = 0
    while i < len(chain):
        if _fit(chain, i, i, tol) is None:
            # Đường Bézier không khớp thẳng hay cung (ví dụ chữ S): tách thành các dây cung.
            item = chain[i]
            chain[i : i + 1] = [
                _Item("l", item.points[k : k + 2].copy(), item.path) for k in range(len(item.points) - 1)
            ]
            continue
        # Mở rộng kiểu phi nước đại (bước gấp đôi) để chuỗi dài không tốn O(n²) lần khớp;
        # bước 1 thất bại thì thử thêm j+2 vì cung từ nét thẳng cần ít nhất ba dây cung.
        j, step = i, 1
        while True:
            k = min(j + step, len(chain) - 1)
            if k > j and _fit(chain, i, k, tol) is not None:
                j, step = k, step * 2
            elif step > 1:
                step = 1
            elif j + 2 < len(chain) and _fit(chain, i, j + 2, tol) is not None:
                j += 2
            else:
                break
        runs.append([i, j])
        i = j + 1

    def kind(run: list[int]) -> str:
        fit = _fit(chain, run[0], run[1], tol)
        return fit[0].type if fit else ""

    # Đoạn thẳng tham lam hay nuốt vài dây cung đầu của cung kề: trả các dây cung đó về cho cung.
    for left, right in itertools.pairwise(runs):
        if kind(left) == "line" and kind(right) == "arc":
            while left[1] > left[0] and (f := _fit(chain, left[1], right[1], tol)) and f[0].type == "arc":
                left[1] -= 1
                right[0] -= 1
        elif kind(left) == "arc" and kind(right) == "line":
            while right[1] > right[0] and (f := _fit(chain, left[0], right[0], tol)) and f[0].type == "arc":
                left[1] += 1
                right[0] += 1
    out = [fit for run in runs if (fit := _fit(chain, run[0], run[1], tol)) is not None]
    if len(out) != len(runs):
        raise PdfPlanError("Không tách được tim tuyến thành đoạn thẳng và cung.")
    if any(e.type == "line" and len(p) > 2 and e.max_residual_pt > tol / 2 for e, p in out):
        warnings.append("Có đoạn thẳng khớp sát dung sai, nên kiểm tra lại bằng mắt.")
    return out


def _unique(seq: list[str]) -> list[str]:
    return list(dict.fromkeys(seq))


_STATION = re.compile(r"\bKM\s*(\d+)\s*\+\s*(\d{1,3}(?:[.,]\d+)?)(?![\d.,])")
_RADIUS = re.compile(r"(?<![A-Z0-9])R\s*=\s*(\d+(?:[.,]\d+)?)")
_SCALE = re.compile(
    r"(?:\bT[IY]\s*LE\b|\bTL\b|\bSCALE\b)(?:[\s:./()]|\b(?:BAN VE|BINH DO|MAT BANG|NGANG|CHUNG|SCALE|PLAN)\b)*?"
    r"(?<!\d)1\s*[:/]\s*(\d{1,3}(?:[., ]\d{3})+(?![.,]?\d)|\d+(?![.,]?\d))"
)
#: Tỉ lệ không kèm chữ "tỉ lệ": không tự dùng, chỉ để biết trang còn hình vẽ theo tỉ lệ khác.
_BARE_SCALE = re.compile(r"(?<![\d:/.,])1\s*:\s*(\d{1,3}(?:[., ]\d{3})+(?![.,]?\d)|\d+(?![.,]?\d))")
_SCALE_ALONE = re.compile(r"\s*1\s*/\s*(\d{3,6})\s*")
#: "1:1000 (A1), 1:2000 (A3)": bản vẽ khổ lớn hay ghi thêm tỉ lệ cho bản in thu nhỏ.
_SIZED = re.compile(
    r"(?<![A-Z0-9])A(?P<size>[0-4])(?![A-Z0-9]|[-./]\d)|(?<![\d:/.])1\s*[:/]\s*(?P<ratio>\d{1,3}(?:[., ]\d{3})+(?!\d)|\d{2,6})"
)
_SIZED_GAP = re.compile(r"(?:[\s(),:;@=|/-]|\b(?:KHO|GIAY|IN|CHO|TREN|SIZE|SHEET|PAPER|ON|AT|TL|T[IY] LE|SCALE)\b)*")
_PAPER_MM = {0: (841, 1189), 1: (594, 841), 2: (420, 594), 3: (297, 420), 4: (210, 297)}
#: "DO NOT SCALE" chỉ dặn đừng đo trên giấy, không có nghĩa bản vẽ không theo tỉ lệ.
_NO_SCALE = re.compile(r"\bNO\s*SCALE\b|\bNOT\s+TO\s+SCALE\b|\bN\.?T\.?S\b|\bKHONG\s+(?:THEO\s+|CO\s+|DUNG\s+)?T[IY]\s*LE\b")


def _is_date(raw: str) -> bool:
    """1/2024 ở khung tên là tháng và năm. Riêng 1/2000 là tỉ lệ thông dụng nên không coi là ngày."""
    parts = re.fullmatch(r".*1\s*/\s*(\d{4})\s*", raw, re.DOTALL)
    return parts is not None and 1900 <= int(parts[1]) < 2100 and int(parts[1]) != 2000


def _texts(page: pymupdf.Page) -> list[tuple[str, BBox, bool]]:
    """Các dòng chữ (y lên) và thêm cả khối nhiều dòng, vì chữ tỉ lệ có thể xuống dòng."""
    height = page.rect.height
    x0, y0 = page.rect.x0, page.rect.y0
    out = []
    for block in page.get_text("dict").get("blocks", []):
        lines = []
        for line in block.get("lines", []):
            text = unicodedata.normalize(
                "NFC", "".join(decode(s.get("text", ""), encoding_of(s.get("font", ""))) for s in line.get("spans", []))
            )
            if text.strip():
                a, b, c, d = line["bbox"]
                lines.append((text, (a - x0, height - (d - y0), c - x0, height - (b - y0)), False))
        out.extend(lines)
        if len(lines) > 1:
            boxes = np.array([box for _, box, _ in lines])
            box = (boxes[:, 0].min(), boxes[:, 1].min(), boxes[:, 2].max(), boxes[:, 3].max())
            out.append((" ".join(t for t, _, _ in lines), tuple(float(v) for v in box), True))
    return out


def _number(raw: str) -> float:
    return float(raw.replace(",", "."))


def _radius(raw: str, least: float) -> float:
    """Bán kính ghi trên bản vẽ. "3.200" là 3200 m khi đọc thành số lẻ thì nhỏ hơn `least`, mức không đường nào có."""
    value = _number(raw)
    return value * 1000 if value < least and re.fullmatch(r"\d{1,3}[.,]\d{3}", raw) else value


def no_text(doc: pymupdf.Document, page: int | None, any_text: bool) -> None:
    """Báo trang quét khi không tìm được gì và trang chỉ là hình, để nơi gọi thử đọc chữ trong ảnh."""
    from app.drawing.parsers.scan_text import is_scanned  # tránh nhập vòng

    pages = [doc[page - 1]] if page else list(doc)
    if any_text and not (len(pages) == 1 and is_scanned(pages[0])):
        return
    if len(pages) > 1:
        raise PdfPlanError(SCANNED_PAGES)
    if is_scanned(pages[0]):
        raise PdfPlanError(SCANNED_PAGE)
    raise PdfPlanError("Trang này không có chữ đọc được. Hãy chọn trang khác, hoặc nhập bằng tay.")


def _reading_direction(page: pymupdf.Page, wanted: Callable[[str], int]) -> tuple[int, int]:
    """Hướng đọc (trục y xuống) của những dòng chữ `wanted` cho điểm cao nhất.

    Tờ khổ ngang hay được lưu xoay 90° hoặc 180° rồi mới gắn cờ xoay trang, nên tọa độ chữ không theo hướng người đọc.
    """
    votes = {(1, 0): 0}
    for block in page.get_text("dict").get("blocks", []):
        for line in block.get("lines", []):
            along = (round(line["dir"][0]), round(line["dir"][1]))
            text = "".join(decode(s["text"], encoding_of(s["font"])) for s in line["spans"])
            if abs(along[0]) + abs(along[1]) == 1:
                votes[along] = votes.get(along, 0) + wanted(text)
    return max(votes, key=lambda d: votes[d])


def _turned(box: BBox, along: tuple[int, int]) -> BBox:
    """Xoay khung để hướng đọc `along` thành trục x."""
    dx, dy = along
    xs = [x * dx + y * dy for x in (box[0], box[2]) for y in (box[1], box[3])]
    ys = [y * dx - x * dy for x in (box[0], box[2]) for y in (box[1], box[3])]
    return min(xs), min(ys), max(xs), max(ys)


def _plan_rank(page: pymupdf.Page) -> int:
    """Trang nào giống bình đồ hơn thì số nhỏ hơn, theo tên bản vẽ ghi trên trang. Bằng nhau thì lấy trang trước."""
    text = _plain(page_text(page))
    plan, other = bool(_PLAN_TITLE.search(text)), bool(_OTHER_TITLE.search(text))
    return (1 if other else 0) if plan else (3 if other else 2)


def _says_no_scale(texts: list[tuple[str, BBox, bool]]) -> bool:
    return any(_NO_SCALE.search(_plain(text)) for text, _, _ in texts)


def _paper_scales(texts: list[tuple[str, BBox, bool]]) -> dict[int, set[float]]:
    """Tỉ lệ ghi kèm khổ giấy: {1: {1000}, 3: {2000}}. Chỉ ghép khổ và tỉ lệ đứng liền nhau thành từng cặp."""
    out: dict[int, set[float]] = {}
    for text, _, _ in texts:
        plain = _plain(text)
        chain: list[re.Match[str]] = []
        for m in [*(m for m in _SIZED.finditer(plain) if not _is_date(m.group(0))), None]:
            if m and chain and m.lastgroup != chain[-1].lastgroup and _SIZED_GAP.fullmatch(plain, chain[-1].end(), m.start()):
                chain.append(m)
                continue
            if len(chain) % 2 == 0:
                for a, b in zip(chain[::2], chain[1::2], strict=True):
                    size, ratio = a["size"] or b["size"], a["ratio"] or b["ratio"]
                    out.setdefault(int(size), set()).add(float(re.sub(r"[., ]", "", ratio)))
            chain = [m] if m else []
    return out


def _paper_size(page: pymupdf.Page) -> int | None:
    """Khổ A của trang; tờ kéo dài hoặc khổ khác thì không đoán."""
    short, long = sorted(v * PT_TO_PAPER_M * 1000 for v in (page.rect.width, page.rect.height))
    return next((n for n, (a, b) in _PAPER_MM.items() if abs(short / a - 1) < 0.02 and abs(long / b - 1) < 0.02), None)


def _bare_scales(texts: list[tuple[str, BBox, bool]]) -> set[float]:
    read = (float(re.sub(r"[., ]", "", m[1])) for text, _, _ in texts for m in _BARE_SCALE.finditer(_plain(text)))
    return {v for v in read if 100 <= v <= 1e6}


def _labels(texts: list[tuple[str, BBox, bool]]) -> list[PdfLabel]:
    labels: list[PdfLabel] = []
    scales: set[float] = set()
    unscaled = _says_no_scale(texts)
    for text, box, is_block in texts:
        plain = _plain(text)
        box = tuple(round(v, 3) for v in box)
        # Bỏ cụm "NO SCALE" trước, nếu không chữ SCALE của nó sẽ ghép với số ở dòng sau.
        found = [m for m in _SCALE.finditer(_NO_SCALE.sub(" ; ", plain)) if not _is_date(m.group(0))]
        values = [float(re.sub(r"[.,\s]", "", m.group(1))) for m in found]
        if not is_block and not unscaled and (m := _SCALE_ALONE.fullmatch(plain)) and not _is_date(plain):
            found.append(m)
            values.append(float(m.group(1)))
        for m, value in zip(found, values, strict=True):
            if 10 <= value <= 1e6 and value not in scales:  # khối lặp lại dòng: giữ lần đầu
                scales.add(value)
                labels.append(PdfLabel(kind="scale", text=m.group(0).strip(), value=value, bbox=box))
        if is_block:
            continue
        for m in _STATION.finditer(plain):
            value = int(m.group(1)) * 1000 + _number(m.group(2))
            labels.append(PdfLabel(kind="station", text=m.group(0).strip(), value=value, bbox=box))
        for m in _RADIUS.finditer(plain):
            labels.append(
                PdfLabel(kind="radius", text=m.group(0).strip(), value=_radius(m.group(1), 10), bbox=box)
            )
    return [lb for lb in labels if isfinite(lb.value) and lb.value > 0 or lb.kind == "station"]


def _center(box: BBox) -> ShapelyPoint:
    return ShapelyPoint((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def _select(
    paths: list[_Path], layer: str | None, color: str | None, width: float | None
) -> tuple[Selection, list[int]]:
    if layer is not None or color is not None or width is not None:
        rgb = _parse_hex(color) if color is not None else None
        chosen = []
        for k, path in enumerate(paths):
            if layer is not None and path.layer.casefold() != layer.casefold():
                continue
            if rgb is not None and (
                path.color is None
                or max(abs(a - b) for a, b in zip(_parse_hex(path.color), rgb, strict=True)) > 2
            ):
                continue
            if width is not None and (
                path.width is None or abs(path.width - width) > max(0.05, 0.05 * width)
            ):
                continue
            chosen.append(k)
        return "style", chosen
    keyed = [k for k, path in enumerate(paths) if any(w in _plain(path.layer) for w in ("TIM", "CENTER"))]
    if keyed:
        return "layer", keyed
    return "longest", list(range(len(paths)))


def _style(paths: list[_Path], chain: list[_Item]) -> tuple[str | None, str | None, float | None]:
    owners = {item.path for item in chain}
    layers = {paths[k].layer for k in owners}
    colors = {paths[k].color for k in owners}
    widths = {paths[k].width for k in owners}
    return (
        layers.pop() or None if len(layers) == 1 else None,
        colors.pop() if len(colors) == 1 else None,
        widths.pop() if len(widths) == 1 else None,
    )


def _orient(chain: list[_Item], stations: list[PdfLabel], max_dist: float) -> bool:
    """Đảo chuỗi nếu các nhãn lý trình gần tuyến giảm dần theo chiều chuỗi."""
    line = ShapelyLine(np.vstack([chain[0].points] + [it.points[1:] for it in chain[1:]]))
    near = [
        (line.project(_center(s.bbox)), s.value)
        for s in stations
        if line.distance(_center(s.bbox)) <= max_dist
    ]
    if len(near) < 2:
        return False
    along, value = np.array(near).T
    if np.ptp(along) == 0 or np.ptp(value) == 0:
        return False
    from scipy.stats import kendalltau  # nạp mất nửa giây, chỉ nạp khi cần

    # So theo thứ tự từng cặp, để một nhãn lạc của đường khác không đảo chiều cả tuyến.
    return float(kendalltau(along, value).statistic) < 0


def _bbox(points: np.ndarray) -> BBox:
    return (
        float(points[:, 0].min()),
        float(points[:, 1].min()),
        float(points[:, 0].max()),
        float(points[:, 1].max()),
    )


@dataclass(frozen=True)
class _Options:
    page: int | None
    scale: float | None
    layer: str | None
    color: str | None
    width: float | None
    fit_tol: float
    join_tol: float
    max_dist: float
    radius_pct: float
    samples: int
    trace: list[XY] | None = None


def is_image(data: bytes) -> str | None:
    """Đuôi tệp nếu là ảnh PNG hoặc JPEG."""
    if data.startswith(b"\x89PNG\r\n"):
        return "png"
    return "jpg" if data.startswith(b"\xff\xd8\xff") else None


def render_page(data: bytes, page: int | None = None) -> bytes:
    """Hình JPEG của một trang để người dùng chạm lên nét. Cùng giới hạn thời gian và bộ nhớ với việc đọc."""
    return _guarded(data, {"render": page or 1})


def read_pdf_plan(
    data: bytes,
    *,
    page: int | None = None,
    scale: float | None = None,
    layer: str | None = None,
    color: str | None = None,
    width: float | None = None,
    fit_tolerance_pt: float = 0.5,
    join_tolerance_pt: float = 0.5,
    label_max_distance_pt: float = 200.0,
    radius_tolerance_pct: float = 1.0,
    bezier_samples: int = 16,
    trace: list[XY] | None = None,
) -> PdfPlanResult:
    """Đọc một trang PDF vector thành ứng viên tim tuyến chưa xác nhận.

    `page` đánh số từ 1; bỏ trống thì đọc trang đầu tiên có nét vector. `scale` là mẫu số tỉ lệ
    (1000 cho 1:1000) và được ưu tiên hơn chữ tỉ lệ trên bản vẽ. `layer`, `color` (#rrggbb), `width` (pt)
    là bộ lọc nét do người dùng chọn. `trace` là các điểm người dùng chạm lên hình của trang (0..1 theo bề
    ngang và chiều cao, gốc góc trên trái): có thì dò nét trên hình thay cho nét vector. Các dung sai tính bằng point trên giấy, giả định minh họa, chưa duyệt.
    """
    for name, value in (
        ("fit_tolerance_pt", fit_tolerance_pt),
        ("join_tolerance_pt", join_tolerance_pt),
        ("label_max_distance_pt", label_max_distance_pt),
        ("radius_tolerance_pct", radius_tolerance_pct),
    ):
        if not isfinite(value) or value <= 0:
            raise PdfPlanError(f"{name} phải là số dương.")
    if scale is not None and (not isfinite(scale) or not 1 <= scale <= 1e6):
        raise PdfPlanError("Mẫu số tỉ lệ phải từ 1 đến 1 000 000.")
    if not 2 <= bezier_samples <= 256:
        raise PdfPlanError("bezier_samples phải từ 2 đến 256.")
    if width is not None and (not isfinite(width) or width < 0):
        raise PdfPlanError("Bề rộng nét phải là số không âm.")
    if color is not None:
        _parse_hex(color)
    if trace is not None and not (2 <= len(trace) <= 20 and all(0 <= v <= 1 for p in trace for v in p)):
        raise PdfPlanError("Cần 2 đến 20 điểm chạm nằm trong hình.")
    options = _Options(
        page,
        scale,
        layer,
        color,
        width,
        fit_tolerance_pt,
        join_tolerance_pt,
        label_max_distance_pt,
        radius_tolerance_pct,
        bezier_samples,
        trace,
    )
    return PdfPlanResult.model_validate_json(_guarded(data, asdict(options)))


def _guarded(data: bytes, options: dict) -> bytes:
    # Chờ tối đa bằng hạn đọc một tệp, rồi báo bận thay vì giữ yêu cầu mãi.
    if not _READ_SLOTS.acquire(timeout=_READ_SECONDS):
        raise PdfBusyError("Máy chủ đang đọc nhiều tệp PDF khác. Hãy thử lại sau ít giây.")
    try:
        return _run_child(data, options)
    finally:
        _READ_SLOTS.release()


def _run_child(data: bytes, options: dict) -> bytes:
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(p or os.getcwd() for p in sys.path),
        "OPENBLAS_NUM_THREADS": "1",  # mỗi luồng giữ sẵn vùng nhớ riêng
    }
    code = f"from {__name__} import _child_main; _child_main()"
    try:
        done = subprocess.run(
            [sys.executable, "-P", "-c", code],
            input=json.dumps(options).encode() + b"\n" + data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            timeout=_READ_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise PdfPlanError(_TOO_HEAVY) from None
    if done.returncode:  # hết bộ nhớ thường làm MuPDF dừng hẳn, không kịp báo lỗi
        _log.warning("Tiến trình đọc PDF dừng với mã %s", done.returncode)
        raise PdfPlanError(_TOO_HEAVY)
    if done.stdout.startswith(b"!"):
        raise PdfPlanError(**json.loads(done.stdout[1:]))
    return done.stdout


def _child_main() -> None:
    """Điểm vào của tiến trình con: tùy chọn và PDF ở stdin, kết quả JSON (hoặc "!" và lỗi) ở stdout."""
    output = os.dup(1)
    os.dup2(2, 1)  # MuPDF in cảnh báo ra stdout
    options = json.loads(sys.stdin.buffer.readline())
    data = sys.stdin.buffer.read()
    if resource is not None:
        try:
            limit = _READ_MEMORY + len(data)
            resource.setrlimit(resource.RLIMIT_DATA, (limit, limit))
            # Tiến trình cha chết giữa chừng thì con vẫn tự dừng.
            resource.setrlimit(resource.RLIMIT_CPU, (_READ_SECONDS, _READ_SECONDS))
        except (ValueError, OSError):  # hệ điều hành không hỗ trợ: còn hạn thời gian của tiến trình cha
            pass
    try:
        if "render" in options:
            reply = _open(data, options["render"], lambda doc: _render(doc[options["render"] - 1], 2000).tobytes("jpeg"))
        elif "scan" in options:
            from app.drawing.parsers.scan_text import clean_image  # tránh nhập vòng

            page = options["page"]
            reply = _open(data, page, lambda doc: clean_image(doc[(page or 1) - 1]))
        elif "stakes" in options:
            from app.drawing.parsers.pdf_profile import fit_stakes  # tránh nhập vòng

            reply = fit_stakes(options["stakes"]).model_dump_json().encode()
        elif "profile" in options:
            from app.drawing.parsers.pdf_profile import read_profile  # tránh nhập vòng

            page = options["page"]
            reply = _open(data, page, lambda doc: read_profile(doc, page, options["scanned"])).model_dump_json().encode()
        elif "section" in options:
            from app.drawing.parsers.pdf_section import read_section  # tránh nhập vòng

            page = options["page"]
            reply = _open(data, page, lambda doc: read_section(doc, page, options["scanned"])).model_dump_json().encode()
        else:
            o = _Options(**options)
            sha = hashlib.sha256(data).hexdigest()
            reply = _open(data, o.page, lambda doc: _read(doc, sha, o)).model_dump_json().encode()
    except PdfPlanError as exc:
        reply = b"!" + json.dumps({"message": str(exc), "stakes": exc.stakes, "hints": exc.hints}).encode()
    with os.fdopen(output, "wb") as stream:
        stream.write(reply)


def _open[T](data: bytes, page: int | None, work: Callable[[pymupdf.Document], T]) -> T:
    try:
        doc = pymupdf.open(stream=data, filetype=is_image(data) or "pdf")
    except Exception as exc:
        raise PdfPlanError("Không đọc được PDF, hãy kiểm tra tệp.") from exc
    with doc:
        if doc.needs_pass:
            raise PdfPlanError("PDF có mật khẩu, không đọc được.")
        if page is not None and not 1 <= page <= doc.page_count:
            raise PdfPlanError(f"Tệp có {doc.page_count} trang, không có trang {page}.")
        try:
            return work(doc)
        except PdfPlanError:
            raise
        except MemoryError:
            raise PdfPlanError(_TOO_HEAVY) from None
        except Exception as exc:  # cấu trúc PDF hỏng giữa chừng
            if re.search(r"alloc|memory", str(exc), re.IGNORECASE):
                raise PdfPlanError(
                    "Hình quá lớn để xử lý. Hãy lưu lại thành JPEG hoặc ảnh xám, hoặc giảm độ phân giải (300 dpi là đủ)."
                ) from None
            raise PdfPlanError("Không đọc được nội dung PDF, hãy kiểm tra tệp.") from exc


def _render(pg: pymupdf.Page, side: int) -> pymupdf.Pixmap:
    longest = max(pg.rect.width, pg.rect.height, 1)
    # Ảnh thì không phóng quá số điểm ảnh thật; trang PDF dò ở 200 dpi.
    real = 200 / 72 if pg.parent.is_pdf else max(max(i["width"], i["height"]) for i in pg.get_image_info()) / longest
    zoom = min(side / longest, real)
    return pg.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB, alpha=False)


def _unsized(pg: pymupdf.Page) -> bool:
    """Ảnh chụp thường không ghi độ phân giải, hoặc ghi 72 dpi cho có."""
    return any(i["xres"] in (72, 96) for i in pg.get_image_info())


def _uneven(data: bytes) -> bool:
    """PNG có độ phân giải ngang khác dọc: thư viện chỉ đọc số ngang nên hình bị méo."""
    at = data.find(b"pHYs", 0, 4096) + 4
    if not data.startswith(b"\x89PNG") or at < 4:
        return False
    across, down = (int.from_bytes(data[at + k : at + k + 4], "big") for k in (0, 4))
    return min(across, down) > 0 and abs(across / down - 1) > 0.02


def _traced(pg: pymupdf.Page, o: _Options, warnings: list[str]) -> tuple[list[_Item], float]:
    """Nét dò được trên hình của trang, và dung sai khớp không mịn hơn điểm ảnh."""
    if not pg.parent.is_pdf and _uneven(pg.parent.stream):
        raise PdfPlanError("Ảnh có độ phân giải ngang và dọc khác nhau nên hình bị méo. Hãy lưu lại thành JPEG hoặc quét lại.")
    pix = _render(pg, MAX_SIDE)
    rgb = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, : pix.width * 3]
    try:
        line, inked = trace_ink(
            rgb.reshape(pix.height, pix.width, 3), [(x * (pix.width - 1), y * (pix.height - 1)) for x, y in o.trace or []]
        )
    except RasterTraceError as exc:
        raise PdfPlanError(str(exc)) from None
    pt = pg.rect.width / pix.width
    points = np.column_stack([(line[:, 0] + 0.5) * pt, pg.rect.height - (line[:, 1] + 0.5) * pt])
    if pix.width * pix.height < 500_000:
        warnings.append("Hình có ít điểm ảnh nên bán kính và chiều dài kém chính xác. Nên dùng bản quét rõ hơn.")
    warnings.append(
        f"Tim tuyến dò trên hình theo {len(o.trace or [])} điểm người dùng chạm, mỗi điểm ảnh ứng {pt:.2f} pt trên trang"
        + (f"; {100 * inked:.0f}% chiều dài có nét, phần còn lại nối qua chỗ hở" if inked < 0.95 else "")
        + ". Hình quét hoặc ảnh chụp có thể bị nghiêng, méo; hãy đối chiếu bán kính ghi trên bản vẽ."
    )
    return [_Item("l", points[i : i + 2].copy(), 0) for i in range(len(points) - 1)], max(o.fit_tol, 1.5 * pt)


def _has_strokes(pg: pymupdf.Page) -> bool:
    found = False

    def visit(drawing: dict) -> None:
        nonlocal found
        found = found or ("s" in (drawing.get("type") or "") and bool(drawing.get("items")))

    _each_drawing(pg, visit)
    return found


def _sizes_agree(noted: dict[int, set[float]], found: list[float]) -> bool:
    """Mỗi khổ một tỉ lệ, không còn tỉ lệ nào khác, và tỉ lệ giữa các khổ đúng bằng mức thu nhỏ của giấy."""
    if any(len(values) > 1 for values in noted.values()) or set(found) != set().union(*noted.values()):
        return False
    full = [min(values) * _PAPER_MM[size][1] for size, values in noted.items()]
    return max(full) <= 1.02 * min(full)


def _scale(
    labels: list[PdfLabel],
    scale: float | None,
    warnings: list[str],
    noted: dict[int, set[float]],
    paper: int | None,
    bare: set[float],
) -> tuple[float | None, str | None]:
    found = sorted({lb.value for lb in labels if lb.kind == "scale"}.union(*noted.values()))
    if found and not noted and scale is None:
        found = sorted({*found, *bare})
    shown = ", ".join(f"1:{v:g}" for v in found)
    if scale is not None:
        if found and any(v != scale for v in found):
            warnings.append(
                f"Tỉ lệ nhập 1:{scale:g} khác tỉ lệ ghi trên bản vẽ ({shown}). Đang dùng tỉ lệ nhập."
            )
        return float(scale), "parameter"
    if noted:
        pairs = ", ".join(f"1:{v:g} cho khổ A{n}" for n, values in sorted(noted.items()) for v in sorted(values))
        on = f"Trang này khổ A{paper}" if paper is not None else "Trang này không đúng khổ giấy A nào"
        if paper in noted and _sizes_agree(noted, found):
            value = min(noted[paper])
            warnings.append(
                f"Bản vẽ ghi {pairs}. {on} nên dùng 1:{value:g}. Nếu PDF đã bị in hoặc xuất co giãn thì chiều dài sai; "
                "hãy đối chiếu một kích thước đã biết."
            )
            return value, "text"
        warnings.append(f"Bản vẽ ghi {pairs}. {on} nên không tự chọn: hãy nhập tỉ lệ. Chưa ra số mét.")
        return None, None
    if len(found) == 1:
        warnings.append(
            f"Tỉ lệ 1:{found[0]:g} đọc từ chữ trên bản vẽ. Nếu PDF đã bị in hoặc xuất co giãn thì chiều dài sai; "
            "hãy đối chiếu một kích thước đã biết."
        )
        return found[0], "text"
    if found:
        warnings.append(
            f"Bản vẽ ghi nhiều tỉ lệ ({shown}). Không tự chọn: hãy nhập tỉ lệ. Chưa ra số mét."
        )
    else:
        warnings.append("Không xác định được tỉ lệ bản vẽ. Chưa ra số mét; hãy nhập tỉ lệ.")
    return None, None


def _warn_no_scale(texts: list[tuple[str, BBox, bool]], denominator: float | None, warnings: list[str]) -> None:
    if _says_no_scale(texts):
        warnings.append(
            "Trên trang có ghi “không theo tỉ lệ” (NO SCALE). "
            + ("Tỉ lệ đang dùng có thể chỉ đúng cho một phần bản vẽ; hãy đối chiếu một kích thước đã biết."
               if denominator else "Chỉ nhập tỉ lệ khi biết chắc hình được vẽ đúng tỉ lệ.")
        )


def _polyline(chain: list[_Item]) -> np.ndarray:
    return np.vstack([chain[0].points] + [it.points[1:] for it in chain[1:]])


def _tangent(points: np.ndarray, tol: float, tries: int | None = None) -> list[tuple[PdfElement, np.ndarray]] | None:
    try:
        fitted = fit_tangent(points, tol, tries)
    except TooHard:
        return None
    out = []
    for piece in fitted or []:
        start, end = np.array(piece.start), np.array(piece.end)
        element = PdfElement(
            type="line", start_pt=piece.start, end_pt=piece.end, length_pt=piece.length, max_residual_pt=piece.residual
        )
        ends = np.vstack([start, end])
        if piece.curvature:
            radius, sweep = 1 / abs(piece.curvature), piece.curvature * piece.length
            heading = atan2(*(end - start)[::-1]) - sweep / 2
            side = 1 if sweep > 0 else -1
            center = start + side * radius * np.array([-np.sin(heading), np.cos(heading)])
            element = element.model_copy(update={
                "type": "arc", "radius_pt": radius, "center_pt": (float(center[0]), float(center[1])),
                "dir": "left" if sweep > 0 else "right",
            })
            angles = atan2(*(start - center)[::-1]) + np.linspace(0, sweep, 65)
            ends = center + radius * np.column_stack([np.cos(angles), np.sin(angles)])
        out.append((element, ends))
    return out or None


_SMOOTH = radians(0.25)  # hướng ở chỗ nối lệch chưa tới mức này là tiếp tuyến
_TIGHTER = (0.04, 0.1, 0.25, 0.5)  # phần của dung sai
_FEW = 16  # số yếu tố nhiều nhất để khớp cả tuyến một lần
_TRIES = 60  # tuyến thật 6 đường cong cần nhiều nhất chừng 50 lần chỉnh
_DENSE = 400  # số điểm rải đều trên nét vector trước khi khớp cả tuyến


def _breaks(segments: list[tuple[PdfElement, np.ndarray]]) -> float:
    """Góc gãy lớn nhất (rad) giữa các yếu tố liền nhau."""

    def directions(e: PdfElement) -> tuple[float, float]:
        chord = atan2(e.end_pt[1] - e.start_pt[1], e.end_pt[0] - e.start_pt[0])
        half = e.length_pt / e.radius_pt / 2 * (1 if e.dir == "left" else -1) if e.radius_pt else 0.0
        return chord - half, chord + half

    ways = [directions(e) for e, _ in segments]
    return max((abs(remainder(b[0] - a[1], tau)) for a, b in itertools.pairwise(ways)), default=0.0)


def _drawn(
    chain: list[_Item], tol: float, warnings: list[str], whole: bool = True
) -> list[tuple[PdfElement, np.ndarray]]:
    """Đoạn thẳng và cung của nét vector.

    Bộ khớp tham lam lấy đúng từng nét gốc, nhưng hai cung chạm nhau vẽ bằng dây cung ngắn thì nó kéo mỗi cung quá chỗ
    nối trong phạm vi dung sai, làm gãy hướng và sai bán kính. Khi đó thử dung sai chặt hơn, vì nét CAD vốn chính xác;
    vẫn gãy thì khớp cả tuyến nối tiếp tuyến một lần (chậm, nên chỉ làm khi `whole` và tuyến có ít yếu tố).
    """
    notes: list[str] = []
    pieces = _segment(chain, tol, notes)
    if _breaks(pieces) > _SMOOTH:
        points = _polyline(chain)
        for part in _TIGHTER:
            try:
                tight = _segment(chain, part * tol, [])
            except PdfPlanError:
                break
            if _breaks(tight) <= _SMOOTH and _follows(tight, points, tol):
                return tight
            if len(tight) > 2 * len(pieces):
                break  # nét vẽ tay hoặc dây cung dài: siết nữa chỉ thêm mảnh vụn
        for curved in (False, True) if whole and len(pieces) <= _FEW else ():
            smooth = _tangent(_evenly(_rounded(points) if curved else points), tol, _TRIES)
            if smooth and _follows(smooth, points, tol):
                if curved:
                    warnings.append(
                        "Có đường cong vẽ bằng ít dây cung dài. Hệ thống coi là cung tròn đi qua các đỉnh; "
                        "hãy đối chiếu bán kính ghi trên bản vẽ."
                    )
                return smooth
    warnings += notes
    return pieces


def _evenly(points: np.ndarray) -> np.ndarray:
    along = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(points, axis=0).T))])
    even = np.linspace(0, along[-1], max(_DENSE, min(len(points), 4 * _DENSE)))
    return np.column_stack([np.interp(even, along, points[:, i]) for i in (0, 1)])


def _rounded(points: np.ndarray) -> np.ndarray:
    """Trả độ võng cho các dây cung dài: dây có hai đầu cùng rẽ một phía thì thay bằng cung có góc chắn tương ứng."""
    chords = np.diff(points, axis=0)
    sizes = np.hypot(*chords.T)
    way = np.arctan2(chords[:, 1], chords[:, 0])
    turn = np.concatenate([[0], (np.diff(way) + np.pi) % tau - np.pi, [0]])
    share = np.linspace(0, 1, 9)[:-1]
    out = []
    for i, size in enumerate(sizes):
        a, b = turn[i], turn[i + 1]
        near = min(sizes[max(0, i - 1) : i + 2])
        swept = max(a, b, key=abs) if a * b > 0 and size <= 1.5 * near and max(abs(a), abs(b)) < 0.8 else 0.0
        normal = np.array([chords[i][1], -chords[i][0]])  # bụng cung nằm phía ngoài chỗ rẽ
        out.append(points[i] + share[:, None] * chords[i] + (swept / 2 * share * (1 - share))[:, None] * normal)
    return np.vstack([*out, points[-1:]])


def _follows(pieces: list[tuple[PdfElement, np.ndarray]], corners: np.ndarray, tol: float) -> bool:
    """Mọi đỉnh vẽ nằm sát tuyến, và mỗi cung có ít nhất bốn đỉnh: góc gãy thật không bị vê tròn thành cung nhỏ."""
    path = ShapelyLine(np.vstack([pts for _, pts in pieces]))
    spots = np.unique(np.round(corners, 6), axis=0)
    if shapely.distance(path, shapely.points(spots)).max() > 1.2 * tol:
        return False
    return all(
        e.type == "line" or (shapely.distance(ShapelyLine(pts), shapely.points(spots)) <= 1.2 * tol).sum() >= 4 for e, pts in pieces
    )


def _candidate(
    n: int,
    chain: list[_Item],
    paths: list[_Path],
    selection: Selection,
    k: float | None,
    stations: list[PdfLabel],
    o: _Options,
    warnings: list[str],
) -> tuple[PdfCandidate, list[np.ndarray]]:
    flipped = _orient(chain, stations, o.max_dist)
    if flipped:
        chain = [it.reversed() for it in reversed(chain)]
    points = _polyline(chain)
    if selection == "trace":
        segments = _tangent(points, o.fit_tol) or _segment(chain, o.fit_tol, warnings)
    else:
        segments = _drawn(chain, o.fit_tol, warnings, whole=n == 1)
    sta = 0.0
    elements = []
    for element, _ in segments:
        if k is not None:
            element.sta_start_m = sta
            element.length_m = element.length_pt * k
            element.radius_m = element.radius_pt * k if element.radius_pt else None
            sta += element.length_m
        elements.append(element)
    layer, color, width = _style(paths, chain)
    candidate = PdfCandidate(
        id=f"C{n}",
        selection=selection,
        layer=layer,
        color=color,
        width=width,
        length_pt=sum(e.length_pt for e in elements),
        length_m=sta if k is not None else None,
        reversed=flipped,
        bbox=_bbox(points),
        points_pt=[(float(x), float(y)) for x, y in points],
        points_local_m=[(float(x), float(y)) for x, y in (points - points[0]) * k] if k is not None else None,
        elements=elements,
    )
    return candidate, [pts for _, pts in segments]


def _attach_labels(
    main: PdfCandidate,
    pieces: list[np.ndarray],
    labels: list[PdfLabel],
    k: float | None,
    o: _Options,
    warnings: list[str],
) -> None:
    line = ShapelyLine(main.points_pt)
    for label in labels:
        if label.kind == "scale":
            continue
        point = _center(label.bbox)
        label.distance_pt = float(line.distance(point))
        if label.kind == "station" and label.distance_pt <= o.max_dist and k is not None:
            label.along_m = float(line.project(point)) * k
    arcs = [(idx, ShapelyLine(pts)) for idx, pts in enumerate(pieces) if main.elements[idx].type == "arc"]
    radius_labels = sorted(
        (lb for lb in labels if lb.kind == "radius"),
        key=lambda lb: min((shape.distance(_center(lb.bbox)) for _, shape in arcs), default=0.0),
    )
    for label in radius_labels:
        if not arcs:
            break
        dist, idx = min((shape.distance(_center(label.bbox)), idx) for idx, shape in arcs)
        if dist > o.max_dist:
            continue
        element = main.elements[idx]
        if element.label_radius_m is not None:
            warnings.append(f"Cung {idx} có nhiều nhãn bán kính gần; chỉ dùng nhãn gần nhất.")
            continue
        label.element_index = idx
        element.label_radius_m = label.value
        if element.radius_m is None:
            warnings.append(f"Cung {idx}: có nhãn {label.text} nhưng chưa có tỉ lệ để so bán kính.")
            continue
        dev = (element.radius_m - label.value) / label.value * 100
        element.radius_deviation_pct = dev
        if abs(dev) > o.radius_pct:
            warnings.append(
                f"Cung {idx}: ghi {label.text} nhưng bán kính khớp từ nét là {element.radius_m:.2f} m "
                f"(lệch {dev:+.2f}%). Cần kiểm tra tỉ lệ hoặc nhãn."
            )
    near = sorted((lb for lb in labels if lb.along_m is not None), key=lambda lb: lb.along_m or 0)
    for a, b in itertools.pairwise(near):
        d_label, d_drawn = b.value - a.value, (b.along_m or 0) - (a.along_m or 0)
        if d_label > 0 and abs(d_drawn - d_label) / d_label > o.radius_pct / 100:
            warnings.append(
                f"Khoảng giữa {a.text} và {b.text} theo nhãn là {d_label:g} m nhưng đo trên nét là "
                f"{d_drawn:.2f} m (vị trí chữ có thể lệch khỏi cọc, chỉ để tham khảo)."
            )


def _start(labels: list[PdfLabel], k: float | None, length: float | None) -> PdfStart | None:
    """Cần ít nhất hai nhãn cách xa nhau cùng chỉ một lý trình đầu; một nhãn không cho biết chiều tuyến."""
    read = [(lb.along_m, lb.value - lb.along_m) for lb in labels if lb.kind == "station" and lb.along_m is not None]
    if k is None or length is None or len(read) < 2:
        return None
    along, start = np.array(read).T
    tolerance = _LABEL_SHIFT_PT * k + 0.01 * length
    agree = max((np.abs(start - s) <= tolerance for s in start), key=np.count_nonzero)
    if 2 * np.count_nonzero(agree) <= len(read) or np.ptp(along[agree]) <= 2 * tolerance:
        return None
    return PdfStart(chainage_m=float(np.median(start[agree])), tolerance_m=tolerance)


def _read(doc: pymupdf.Document, sha: str, o: _Options) -> PdfPlanResult:
    warnings: list[str] = []
    numbers = [o.page] if o.page is not None else list(range(1, doc.page_count + 1))
    vector_pages = [n for n in numbers if doc.is_pdf and _has_strokes(doc[n - 1])]

    def result(status: str, number: int | None, **extra: object) -> PdfPlanResult:
        fields: dict[str, object] = {
            "scale_denominator": None,
            "scale_source": None,
            "meters_per_pt": None,
            "candidates": [],
            "labels": [],
            "fit_tolerance_pt": o.fit_tol,
        }
        fields.update(extra)
        if number is not None:
            fields["page_size_pt"] = (doc[number - 1].rect.width, doc[number - 1].rect.height)
        return PdfPlanResult(
            status=status,
            file_sha256=sha,
            page=number,
            page_count=doc.page_count,
            warnings=_unique(warnings),
            **fields,
        )

    if o.trace:
        return _read_trace(doc[numbers[0] - 1], o, warnings, lambda **extra: result("ok", numbers[0], **extra))
    if not vector_pages:
        has_images = not doc.is_pdf or any(doc[n - 1].get_images() for n in numbers)
        has_text = any(doc[n - 1].get_text().strip() for n in numbers)
        if has_images and not has_text:
            warnings.append(
                "Tệp chỉ có hình (bản quét hoặc ảnh chụp). Hãy chạm hai đầu nét tim tuyến trên hình để dò."
            )
            return result("needs_ocr", numbers[0])
        warnings.append("Không có nét vector trên trang để đọc tim tuyến.")
        if has_images:
            warnings.append("Trang có ảnh nhúng: nếu tuyến nằm trong ảnh, hãy chạm hai đầu nét trên hình để dò.")
        return result("no_vector", numbers[0])
    chosen = min(vector_pages, key=lambda n: _plan_rank(doc[n - 1])) if len(vector_pages) > 1 else vector_pages[0]
    if o.page is None and doc.page_count > 1:
        warnings.append(
            f"Tệp có {doc.page_count} trang, trang có nét vector: {', '.join(map(str, vector_pages))}. "
            f"Đang đọc trang {chosen}, chọn theo tên bản vẽ ghi trên trang. Nếu không phải bình đồ thì nhập số trang khác."
        )
    pg = doc[chosen - 1]
    if pg.rotation:
        warnings.append(f"Trang xoay {pg.rotation}°: tọa độ theo trang chưa xoay, cần kiểm tra hướng.")
    paths = _paths(pg, o.samples, o.join_tol)
    texts = _texts(pg)
    labels = _labels(texts)
    denominator, source = _scale(labels, o.scale, warnings, _paper_scales(texts), _paper_size(pg), _bare_scales(texts))
    _warn_no_scale(texts, denominator, warnings)
    k = denominator * PT_TO_PAPER_M if denominator else None
    scale_fields = {
        "scale_denominator": denominator,
        "scale_source": source,
        "meters_per_pt": k,
        "labels": labels,
    }
    warnings.append(LOCAL_FRAME_WARNING)
    selection, picked = _select(paths, o.layer, o.color, o.width)
    if selection == "longest":
        warnings.append(
            "Không có lớp tên chứa TIM/CENTER và không có bộ lọc: chọn chuỗi nét liền dài nhất. "
            "Độ tin cậy thấp, cần người chọn lại."
        )
    items = _distinct([it for idx in picked for it in paths[idx].items])
    chains = [c for c in _chains(items, o.join_tol) if c]
    if selection != "longest":
        chains, gaps = _bridged(chains, paths, o.join_tol)
        if gaps:
            warnings.append(f"Nét tim tuyến bị ngắt, hệ thống đã nối {gaps} chỗ hở ngắn nằm thẳng hàng. Hãy kiểm tra lại bằng mắt.")
    chains.sort(key=lambda c: -_length(_polyline(c)))
    if any(len(c) > _MAX_CHAIN_ITEMS for c in chains):
        warnings.append(
            f"Bỏ qua chuỗi có hơn {_MAX_CHAIN_ITEMS} nét (quá dày để khớp). Hãy lọc theo lớp, màu hoặc nét."
        )
        chains = [c for c in chains if len(c) <= _MAX_CHAIN_ITEMS]
    pieces = len(chains)
    chains = chains[:_MAX_CANDIDATES]
    if not chains:
        warnings.append("Không tìm thấy nét phù hợp với lựa chọn tim tuyến.")
        return result("no_candidate", chosen, **scale_fields)
    if pieces > 1 and selection != "longest":
        warnings.append(f"Có {pieces} chuỗi nét rời nhau trong lựa chọn; ứng viên C1 là chuỗi dài nhất.")
    stations = [lb for lb in labels if lb.kind == "station"]
    built = []
    for chain in chains:
        try:
            built.append(_candidate(len(built) + 1, chain, paths, selection, k, stations, o, warnings))
        except PdfPlanError as exc:  # một nét ngoằn ngoèo không được làm hỏng các nét còn lại
            failed = exc
    if not built:
        raise failed
    _attach_labels(built[0][0], built[0][1], labels, k, o, warnings)
    warnings.append(UNCONFIRMED_WARNING)
    start = _start(labels, k, built[0][0].length_m)
    return result("ok", chosen, **scale_fields, candidates=[c for c, _ in built], start=start)


def _read_trace(
    pg: pymupdf.Page, o: _Options, warnings: list[str], result: Callable[..., PdfPlanResult]
) -> PdfPlanResult:
    # Trang xoay thì hình dò theo chiều đang hiển thị, còn vị trí chữ theo trang gốc: chỉ dùng chữ tỉ lệ.
    texts = _texts(pg) if pg.parent.is_pdf else []
    labels = [lb for lb in _labels(texts) if lb.kind == "scale" or not pg.rotation]
    denominator, source = _scale(labels, o.scale, warnings, _paper_scales(texts), _paper_size(pg), _bare_scales(texts))
    _warn_no_scale(texts, denominator, warnings)
    unsized = not pg.parent.is_pdf and _unsized(pg)
    if unsized and o.scale is not None:
        warnings.append(
            "Ảnh không ghi khổ giấy thật (độ phân giải trống hoặc 72, 96 dpi), nên tỉ lệ in trên bản vẽ không dùng được để đổi ra mét. "
            "Chỉ dùng khi tỉ lệ này tính từ hai điểm trên bản đồ."
        )
    k = denominator * PT_TO_PAPER_M if denominator else None
    items, tolerance = _traced(pg, o, warnings)
    o = replace(o, fit_tol=tolerance)
    stations = [lb for lb in labels if lb.kind == "station"]
    path = _Path(layer="", color=None, width=None, items=items)
    candidate, pieces = _candidate(1, items, [path], "trace", k, stations, o, warnings)
    _attach_labels(candidate, pieces, labels, k, o, warnings)
    warnings += [LOCAL_FRAME_WARNING, UNCONFIRMED_WARNING]
    return result(
        scale_denominator=denominator, scale_source=source, meters_per_pt=k, labels=labels,
        candidates=[candidate], fit_tolerance_pt=tolerance, unsized_image=unsized, start=_start(labels, k, candidate.length_m),
    )


def heading(element: PdfElement) -> float:
    """Phương vị (độ, theo chiều kim đồng hồ từ trục y của trang) tại đầu yếu tố."""
    sx, sy = element.start_pt
    if element.type == "line" or element.center_pt is None:
        dx, dy = element.end_pt[0] - sx, element.end_pt[1] - sy
    else:
        vx, vy = sx - element.center_pt[0], sy - element.center_pt[1]
        dx, dy = (-vy, vx) if element.dir == "left" else (vy, -vx)
    return degrees(atan2(dx, dy)) % 360


def draft_infra(
    result: PdfPlanResult, project: Project, *, filename: str, candidate: str = "C1"
) -> InfraModel | None:
    """Ứng viên thành `InfraModel` nháp trong hệ cục bộ; mọi trường có nguồn gốc nhưng chưa xác nhận.

    Trả None khi chưa có tỉ lệ: không có số mét thì không dựng tuyến.
    """
    chosen = next((c for c in result.candidates if c.id == candidate), None)
    if chosen is None or result.meters_per_pt is None or result.page is None:
        return None
    k = result.meters_per_pt
    origin = np.array(chosen.points_pt[0])
    confidence = {"layer": 0.6, "style": 0.5, "longest": 0.3, "trace": 0.4}[chosen.selection]
    style = f"ứng viên {chosen.id}, lớp {chosen.layer or '-'}, màu {chosen.color or '-'}, nét {chosen.width or '-'} pt"
    horizontal: list[Horizontal] = []
    provenance: dict[str, Provenance] = {}

    def record(field: str, raw: str, element: PdfElement) -> None:
        provenance[f"alignments[A1].horizontal[{len(horizontal) - 1}].{field}"] = Provenance(
            file_sha256=result.file_sha256,
            page=result.page,
            bbox=_bbox(np.array([element.start_pt, element.end_pt])),
            method="pdf_vector_text",
            raw=raw,
            confidence=confidence,
        )

    for element in chosen.elements:
        sx, sy = (np.array(element.start_pt) - origin) * k
        start = (float(sx), float(sy))
        sta, length = element.sta_start_m or 0.0, element.length_m or 0.0
        if element.type == "line":
            horizontal.append(
                Line(type="line", sta_start=sta, length=length, start=start, bearing_deg=heading(element))
            )
        else:
            if not horizontal:  # RoadModel lưu gốc và phương vị trên Line, như bộ đọc DXF
                horizontal.append(
                    Line(type="line", sta_start=0, length=0, start=start, bearing_deg=heading(element))
                )
            horizontal.append(
                Arc(
                    type="arc",
                    sta_start=sta,
                    length=length,
                    radius=element.radius_m or 0,
                    dir=element.dir or "left",
                )
            )
            label = f"; nhãn R={element.label_radius_m:g}" if element.label_radius_m is not None else ""
            record(
                "radius", f"{style}; bán kính khớp {element.radius_pt:.3f} pt × {k:.6g} m/pt{label}", element
            )
        record("length", f"{style}; dài {element.length_pt:.3f} pt × {k:.6g} m/pt", element)
    return InfraModel(
        project=InfraProject(**project.model_dump()),
        alignments=[
            AlignmentEntry(
                id="A1",
                role="main",
                alignment=Alignment(start_station=0, horizontal=horizontal, vertical=[], superelevation=[]),
            )
        ],
        source=Source(
            file=filename,
            format="pdf",
            warnings=[
                *result.warnings,
                "Nháp từ PDF vector, chưa xác nhận. Không có trắc dọc, mặt cắt; hệ tọa độ cục bộ theo trang.",
            ],
        ),
        provenance=provenance,
    )
