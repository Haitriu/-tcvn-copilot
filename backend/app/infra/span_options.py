"""Thử nhiều cách chia nhịp và chiều dài cho cầu đang có, giữ mặt đường và hai đầu cầu dẫn (CCR-022, CCR-023).

Chỉ trả khối lượng từng cách; xếp theo chi phí là việc của trình duyệt vì đơn giá do người dùng nhập và không gửi
lên máy chủ. Không có ngưỡng tiêu chuẩn hay tỉ lệ dầm mặc định: chiều cao dầm suy từ chính các nhịp người dùng đã
khai, cọc dài thêm theo phần kết cấu nhịp mà trụ nặng nhất phải đỡ. Đây là quy ước để so sánh, không phải thiết kế.
"""

from collections.abc import Iterator
from itertools import pairwise
from math import ceil, floor
from time import monotonic

from pydantic import BaseModel, Field, FiniteFloat

from app.drawing.geometry import elev_at
from app.drawing.models import RoadModel
from app.infra.bridge import BridgeBuildError, bridge_meshes
from app.infra.declare import ALIGNMENT, BridgeForm, _bridge, _check_road, _problems
from app.infra.models import infra_from_road

#: Quy ước khi tìm, không phải giới hạn kỹ thuật: nhịp ngắn nhất được thử, số cách và thời gian tối đa.
SHORTEST, LIMIT = 10.0, 160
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
    wall_max: FiniteFloat | None = Field(
        None, gt=0, le=30, description="Khối đắp cầu dẫn được cao tới bao nhiêu ở đầu cầu (m). Bỏ trống thì giữ nguyên hai đầu cầu.")


class SpanLayout(BaseModel):
    sta_from: float
    approach_start_m: float | None  # chiều dài cầu dẫn; None khi chưa khai
    approach_end_m: float | None
    wall_m: float  # chỗ cao hơn trong hai đầu cầu, từ nền tới mặt đường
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
    """Chiều cao dầm làm tròn lên 5 cm, nhưng không vượt dầm đã khai của nhịp dài bằng hoặc hơn."""
    known = next((depth for at, depth in points if length <= at), None)
    if length <= points[0][0]:
        value = points[0][1]
    elif length >= points[-1][0]:
        value = points[-1][1] * length / points[-1][0]
    else:
        value = next(h + (k - h) * (length - a) / (b - a) for (a, h), (b, k) in pairwise(points) if a <= length <= b)
    rounded = ceil(value / 0.05 - 1e-6) * 5 / 100
    return rounded if known is None else min(rounded, known)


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
    """Dựng lưới để lấy thể tích. Lan can chạy suốt cầu và cầu dẫn nên không đổi giữa các cách, chỉ đo một lần."""

    def __init__(self, road: RoadModel, form: BridgeForm) -> None:
        self.road = road
        self.infra = infra_from_road(road.model_copy(deep=True), alignment_id=ALIGNMENT)
        self.barrier = 0.0
        volumes, _, self.pier_load, self.end_load = self._build(form)
        self.barrier = volumes["barrier"]
        self.current = self._layout(form, volumes)

    def _build(self, form: BridgeForm) -> tuple[dict[str, float], dict[str, float], float, float]:
        """Thể tích từng khoản, cọc theo trụ hoặc mố, phần kết cấu nhịp trụ nặng nhất đỡ và phần mố đỡ (m³)."""
        bridge = _bridge(form)
        _check_road(self.road, bridge)
        self.infra.structures = [bridge]
        volumes, deck = dict.fromkeys(("deck", "body", "pile", "barrier", "approach"), 0.0), [0.0] * len(form.spans)
        piles = {"pier": 0.0, "abutment": 0.0}
        for piece in bridge_meshes(self.infra, bridge.id, ground=form.ground_m).pieces:
            volume = float(piece.mesh.volume)
            volumes[_GROUPS[piece.kind]] += volume
            if piece.kind == "deck":
                deck[piece.index] += volume
            elif piece.kind == "pile":
                piles[piece.owner] += volume
        return volumes, piles, max(((a + b) / 2 for a, b in pairwise(deck)), default=0.0), max(deck[0], deck[-1]) / 2

    def _layout(self, form: BridgeForm, volumes: dict[str, float]) -> SpanLayout:
        def pile(part: object) -> float | None:
            foundation = getattr(part, "foundation", None)
            return foundation.piles.length if foundation and foundation.piles else None

        ends = form.sta_from, form.sta_from + sum(s.length for s in form.spans)
        return SpanLayout(
            sta_from=form.sta_from, approach_start_m=form.approach_start.length if form.approach_start else None,
            approach_end_m=form.approach_end.length if form.approach_end else None,
            wall_m=round(max(elev_at(self.road, s) for s in ends) - form.ground_m, 2),
            spans=[s.length for s in form.spans], depths=[s.deck_depth for s in form.spans], pier_pile_m=pile(form.pier),
            abutment_pile_m=pile(form.abutment), volumes={k: round(v, 3) for k, v in volumes.items()},
        )

    def __call__(self, form: BridgeForm) -> SpanLayout:
        volumes, piles, pier, end = self._build(form.model_copy(update={"barrier": None}))
        volumes["barrier"] = self.barrier
        for name, load, base in (("pier", pier, self.pier_load), ("abutment", end, self.end_load)):
            foundation = getattr(getattr(form, name), "foundation", None)
            if foundation and foundation.piles and base and load / base > 1 + 1e-6:
                longer = ceil(foundation.piles.length * load / base * 2 - 1e-6) / 2
                volumes["pile"] += piles[name] * (longer / foundation.piles.length - 1)  # cọc là lăng trụ
                foundation.piles.length = longer
        return self._layout(form, volumes)


def _lowered(road: RoadModel, form: BridgeForm, wall_max: float) -> tuple[float, float] | None:
    """Hai đầu cầu sau khi kéo dài ra ngoài cho khối đắp không cao quá mức cho phép. None khi hết cầu dẫn mà vẫn cao."""
    end = form.sta_from + sum(s.length for s in form.spans)
    found = []
    for sta, step, approach in ((form.sta_from, -0.5, form.approach_start), (end, 0.5, form.approach_end)):
        left = approach.length if approach else 0.0
        while elev_at(road, sta) - form.ground_m > wall_max + 1e-9:
            left -= abs(step)
            if left < 1:  # cầu dẫn còn lại phải dựng được
                return None
            sta += step
        found.append(sta)
    return found[0], found[1]


def _ends(
    road: RoadModel, form: BridgeForm, reach: tuple[float, float], clear: tuple[float, float], wall_max: float
) -> list[tuple[float, float]]:
    """Các cặp đầu cầu dời vào trong, tới chỗ khối đắp cao đúng mức cho phép và không chạm phần đường bên dưới."""
    start, end = reach
    margin = (form.abutment.length if form.abutment else 0) / 2

    def inward(sta: float, step: float, limit: float, wall: float) -> float:
        while (limit - sta - step) * step >= 0 and elev_at(road, sta + step) - form.ground_m <= wall + 1e-9:
            sta += step
        return sta

    lowest = min(elev_at(road, s) for s in (start, end)) - form.ground_m
    found: list[tuple[float, float]] = []
    for k in range(1, 5):
        wall = lowest + (wall_max - lowest) * k / 4
        a = inward(start, 0.5, clear[0] - margin, wall) if form.approach_start else start
        b = inward(end, -0.5, clear[1] + margin, wall) if form.approach_end else end
        if (a, b) not in found and (a, b) != (start, end) and b - a >= SHORTEST:
            found.append((a, b))
    return found


def find_layouts(road: RoadModel, request: SpanOptionsRequest) -> SpanOptions:
    form = request.form
    if problems := _problems(form):
        raise BridgeBuildError(f"Chưa đủ số liệu để dựng cầu: {'; '.join(problems)}.")
    if form.pier is None:
        raise BridgeBuildError("Hãy khai báo trụ trước, vì mỗi cách chia nhịp cần số trụ khác nhau.")
    if form.ground_m is None:
        raise BridgeBuildError("Hãy nhập cao độ nền trước, vì chưa có nền thì không tính được trụ, mố và cầu dẫn.")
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
    measure = _Measure(road, form)
    current = measure.current
    # Loại dầm và hình dầm theo nhịp dài nhất đang khai.
    model = max(form.spans, key=lambda s: s.length)
    seen, found, deadline, cut = {(form.sta_from, tuple(current.spans))}, [], monotonic() + TIME_LIMIT_S, False
    clear = form.sta_from + low, form.sta_from + high
    ends = form.sta_from, form.sta_from + total
    lowered = _lowered(road, form, request.wall_max) if request.wall_max else ends
    reach = lowered or ends
    shorter = _ends(road, form, reach, clear, request.wall_max) if request.wall_max else []
    # Khối đắp hiện tại cao quá mức cho phép thì chỉ đưa ra cầu dài hơn, không đưa lại chiều dài cũ.
    for start, end in [reach, *shorter]:
        for spans in _layouts(round(end - start, 2), clear[0] - half - start, clear[1] + half - start, longest):
            if (start, tuple(spans)) in seen:
                continue
            if len(found) >= LIMIT or monotonic() > deadline:
                cut = True
                break
            seen.add((start, tuple(spans)))
            draft = form.model_copy(deep=True)
            draft.spans = [model.model_copy(deep=True, update={"length": s, "deck_depth": _depth(points, s)}) for s in spans]
            draft.sta_from = start
            if draft.approach_start:
                draft.approach_start.length += start - form.sta_from
            if draft.approach_end:
                draft.approach_end.length += form.sta_from + total - end
            try:
                found.append(measure(draft))
            except BridgeBuildError:
                continue  # cách chia này không dựng được với hình dầm đang khai
    notes = list(NOTES)
    if cut:
        notes.append(f"Cầu dài nên mới thử {len(found)} cách, chưa hết các cách có thể.")
    if lowered is None:
        notes.append("Không hạ được khối đắp xuống mức này: kéo cầu tới hết cầu dẫn mà nền đường vẫn cao hơn, hoặc đầu đó chưa khai cầu dẫn. Các cách dưới đây có thể đắp cao hơn mức bạn nhập.")
    elif lowered != ends:
        notes.append("Khối đắp đang cao hơn mức này nên cầu được kéo dài ra, cầu dẫn ngắn lại đúng phần đó. Chưa xét trụ và mố mới có vướng lối đi, nhà hay công trình ngầm không.")
    if any(b - a < total - 1e-6 for a, b in shorter):
        notes.append("Cầu ngắn hơn thì khối đắp cao và dài hơn. Chưa xét tường chắn cao đắt hơn trên mỗi khối, lún, ổn định nền đắp và lối đi ngang bị bịt lại.")
    elif request.wall_max and lowered == ends:
        notes.append("Chưa thử được cầu ngắn hơn: khối đắp ở đầu cầu đã cao tới mức này, sát phần đường bên dưới, hoặc chưa khai cầu dẫn.")
    if len({(s.girder_type, s.shape.model_dump_json() if s.shape else "") for s in form.spans}) > 1:
        notes.append("Các nhịp đang khai nhiều loại dầm. Mọi cách chia mới dùng loại của nhịp dài nhất.")
    if current.pier_pile_m is None:
        notes.append("Chưa khai cọc cho trụ, nên kết quả nghiêng về ít trụ và nhịp dài.")
    if len(form.spans) == 1:
        notes.append("Cầu đang có một nhịp nên không biết trụ đang đỡ bao nhiêu, cọc trụ giữ nguyên chiều dài đã khai.")
    return SpanOptions(current=current, options=found, notes=notes)
