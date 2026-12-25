"""Thử nhiều cách chia nhịp cho cầu đang có, giữ hai đầu cầu và mặt đường (CCR-022).

Chỉ trả khối lượng từng cách; xếp theo chi phí là việc của trình duyệt vì đơn giá do người dùng nhập và không gửi
lên máy chủ. Không có ngưỡng tiêu chuẩn hay tỉ lệ dầm mặc định: chiều cao dầm suy từ chính các nhịp người dùng đã
khai, cọc dài thêm theo phần kết cấu nhịp mà trụ nặng nhất phải đỡ. Đây là quy ước để so sánh, không phải thiết kế.
"""

from collections.abc import Iterator
from itertools import pairwise
from math import ceil, floor
from time import monotonic

from pydantic import BaseModel, Field, FiniteFloat

from app.drawing.models import RoadModel
from app.infra.bridge import BridgeBuildError, bridge_meshes
from app.infra.declare import ALIGNMENT, BridgeForm, _bridge, _check_road, _problems
from app.infra.models import infra_from_road

#: Quy ước khi tìm, không phải giới hạn kỹ thuật: nhịp ngắn nhất được thử, số cách và thời gian tối đa.
SHORTEST, LIMIT = 10.0, 40
TIME_LIMIT_S = 20.0
_GROUPS = {"deck": "deck", "pier": "body", "abutment": "body", "footing": "body", "pile": "pile", "barrier": "barrier", "approach": "approach"}

NOTES = [
    ("Chiều cao dầm lấy theo các nhịp bạn đang khai: nội suy giữa các chiều dài đã có, dài hơn thì tăng theo tỉ lệ, "
     "ngắn hơn thì không giảm."),
    "Thân trụ, xà mũ, bệ và số cọc giữ nguyên. Cọc chỉ dài thêm theo phần nặng của kết cấu nhịp mà trụ, mố phải đỡ, chưa tính xe và đất nền.",
    "Chưa kiểm khả năng chịu lực, cách lao lắp và công trình ngầm. Bệ móng có thể lấn vào dưới đường.",
]


class SpanOptionsRequest(BaseModel):
    form: BridgeForm
    clear_sta: FiniteFloat = Field(description="Lý trình tim phần đường bên dưới không được đặt trụ (m).")
    clear_width: FiniteFloat = Field(ge=0, le=500, description="Bề rộng không được đặt trụ (m).")
    depth_max: FiniteFloat = Field(gt=0, le=20, description="Chiều cao dầm lớn nhất (m), để không giảm tĩnh không.")


class SpanLayout(BaseModel):
    spans: list[float]
    depths: list[float]
    pier_pile_m: float | None  # chiều dài cọc trụ, mố; None khi chưa khai cọc
    abutment_pile_m: float | None
    volumes: dict[str, float]  # m³ theo khoản: deck, body, pile, barrier, approach


class SpanOptions(BaseModel):
    current: SpanLayout
    options: list[SpanLayout]
    notes: list[str]


def _depth_rule(form: BridgeForm) -> list[tuple[float, float]]:
    known: dict[float, float] = {}
    for span in form.spans:
        known[span.length] = max(span.deck_depth, known.get(span.length, 0.0))
    points, top = [], 0.0
    for length in sorted(known):  # nhịp dài hơn không được có dầm thấp hơn
        top = max(top, known[length])
        points.append((length, top))
    return points


def _depth(points: list[tuple[float, float]], length: float) -> float:
    if length <= points[0][0]:
        value = points[0][1]
    elif length >= points[-1][0]:
        value = points[-1][1] * length / points[-1][0]
    else:
        value = next(h + (k - h) * (length - a) / (b - a) for (a, h), (b, k) in pairwise(points) if a <= length <= b)
    return ceil(value / 0.05 - 1e-6) * 5 / 100


def _split(total: float, count: int) -> list[float]:
    each = round(total / count, 2)
    return [each] * (count - 1) + [round(total - each * (count - 1), 2)]


def _layouts(total: float, low: float, high: float, longest: float) -> Iterator[list[float]]:
    """Các cách chia đoạn dài `total`, không có trụ trong khoảng `low` tới `high`."""
    shortest = min(SHORTEST, total)
    for count in range(1, int(total / shortest) + 1):
        joints = [total * i / count for i in range(1, count)]
        if total / count <= longest + 1e-9 and not any(low < j < high for j in joints):
            yield _split(total, count)
    left, right = max(low, 0.0), min(high, total)
    left, right = (0.0 if left < shortest else left), (total if total - right < shortest else right)
    room = longest - (right - left)
    if room < -1e-9:
        return
    steps = min(4, int(room / 2.5))
    for step in range(steps + 1):  # nới nhịp chính đều hai phía, tới dài nhất cho phép
        wider = room * step / steps / 2 if step else 0.0
        # Mép nhịp làm tròn ra ngoài tới nửa mét nếu còn trong mức dài nhất.
        a, b = max(0.0, left - wider), min(total, right + wider)
        if ceil(b * 2) / 2 - floor(a * 2) / 2 <= longest + 1e-9:
            a, b = floor(a * 2) / 2, min(total, ceil(b * 2) / 2)
        a, b = round(a, 2), round(b, 2)
        if 0 < a < shortest or 0 < total - b < shortest:
            break
        sides = [x for x in (a, total - b) if x > 0]
        for count in range(1, int(max(sides, default=0) / shortest) + 1):
            target = max(sides) / count
            if target > b - a + 1e-9:  # nhịp biên dài hơn nhịp chính thì thuộc cách chia đều
                continue
            counts = [max(1, round(x / target)) if x > 0 else 0 for x in (a, total - b)]
            parts = [_split(x, n) if n else [] for x, n in zip((a, total - b), counts, strict=True)]
            if all(shortest - 1e-9 <= s <= b - a + 1e-9 for part in parts for s in part):
                yield [*parts[0], round(b - a, 2), *reversed(parts[1])]


class _Measure:
    def __init__(self, road: RoadModel, form: BridgeForm) -> None:
        self.road, self.form = road, form
        self.infra = infra_from_road(road.model_copy(deep=True), alignment_id=ALIGNMENT)

    def __call__(self, form: BridgeForm) -> tuple[dict[str, float], float, float]:
        """Thể tích từng khoản, phần kết cấu nhịp trụ nặng nhất đỡ và phần mố đỡ (m³)."""
        bridge = _bridge(form)
        _check_road(self.road, bridge)
        self.infra.structures = [bridge]
        volumes, deck = dict.fromkeys(("deck", "body", "pile", "barrier", "approach"), 0.0), [0.0] * len(form.spans)
        for piece in bridge_meshes(self.infra, bridge.id, ground=form.ground_m).pieces:
            volume = float(piece.mesh.volume)
            volumes[_GROUPS[piece.kind]] += volume
            if piece.kind == "deck":
                deck[piece.index] += volume
        return volumes, max(((a + b) / 2 for a, b in pairwise(deck)), default=0.0), max(deck[0], deck[-1]) / 2


def _layout(form: BridgeForm, volumes: dict[str, float]) -> SpanLayout:
    def pile(part: object) -> float | None:
        foundation = getattr(part, "foundation", None)
        return foundation.piles.length if foundation and foundation.piles else None

    return SpanLayout(
        spans=[s.length for s in form.spans], depths=[s.deck_depth for s in form.spans], pier_pile_m=pile(form.pier),
        abutment_pile_m=pile(form.abutment), volumes={k: round(v, 3) for k, v in volumes.items()},
    )


def _longer_piles(form: BridgeForm, name: str, ratio: float) -> bool:
    foundation = getattr(getattr(form, name), "foundation", None)
    if ratio <= 1 + 1e-6 or not foundation or not foundation.piles:
        return False
    foundation.piles.length = ceil(foundation.piles.length * ratio * 2 - 1e-6) / 2
    return True


def find_layouts(road: RoadModel, request: SpanOptionsRequest) -> SpanOptions:
    form = request.form
    if problems := _problems(form):
        raise BridgeBuildError(f"Chưa đủ số liệu để dựng cầu: {'; '.join(problems)}.")
    if form.pier is None:
        raise BridgeBuildError("Hãy khai báo trụ trước, vì mỗi cách chia nhịp cần số trụ khác nhau.")
    total = round(sum(s.length for s in form.spans), 2)
    half = max(form.pier.along, form.pier.cap.along if form.pier.cap else 0) / 2
    centre = request.clear_sta - form.sta_from
    low, high = centre - request.clear_width / 2, centre + request.clear_width / 2
    if low < -1e-6 or high > total + 1e-6:
        raise BridgeBuildError("Phần đường không đặt trụ nằm ngoài cầu. Hãy xem lại lý trình và bề rộng.")
    points = _depth_rule(form)
    # Nhịp dài nhất mà dầm chưa vượt mức cho phép.
    if _depth(points, SHORTEST) > request.depth_max + 1e-9:
        raise BridgeBuildError("Chiều cao dầm lớn nhất đang thấp hơn mọi dầm đã khai. Hãy tăng số này.")
    longest = max(
        (x / 10 for x in range(int(SHORTEST * 10), int(total * 10) + 11) if _depth(points, x / 10) <= request.depth_max + 1e-9), default=SHORTEST,
    )
    low, high = low - half, high + half
    measure = _Measure(road, form)
    volumes, pier_load, end_load = measure(form)
    current = _layout(form, volumes)
    # Loại dầm và hình dầm theo nhịp dài nhất đang khai.
    model = max(form.spans, key=lambda s: s.length)
    seen, found, deadline, cut = {tuple(current.spans)}, [], monotonic() + TIME_LIMIT_S, False
    for spans in _layouts(total, low, high, longest):
        if tuple(spans) in seen:
            continue
        if len(found) >= LIMIT or monotonic() > deadline:
            cut = True
            break
        seen.add(tuple(spans))
        draft = form.model_copy(deep=True)
        draft.spans = [model.model_copy(deep=True, update={"length": s, "deck_depth": _depth(points, s)}) for s in spans]
        try:
            volumes, pier, end = measure(draft)
            changed = [_longer_piles(draft, "pier", pier / pier_load if pier_load else 1), _longer_piles(draft, "abutment", end / end_load if end_load else 1)]
            if any(changed):
                volumes, _, _ = measure(draft)
        except BridgeBuildError:
            continue  # cách chia này không dựng được với hình dầm đang khai
        found.append(_layout(draft, volumes))
    notes = list(NOTES)
    if cut:
        notes.append(f"Cầu dài nên mới thử {len(found)} cách, chưa hết các cách có thể.")
    if len({(s.girder_type, s.shape.model_dump_json() if s.shape else "") for s in form.spans}) > 1:
        notes.append("Các nhịp đang khai nhiều loại dầm. Mọi cách chia mới dùng loại của nhịp dài nhất.")
    if current.pier_pile_m is None:
        notes.append("Chưa khai cọc cho trụ, nên kết quả nghiêng về ít trụ và nhịp dài.")
    if len(form.spans) == 1:
        notes.append("Cầu đang có một nhịp nên không biết trụ đang đỡ bao nhiêu, cọc trụ giữ nguyên chiều dài đã khai.")
    return SpanOptions(current=current, options=found, notes=notes)
