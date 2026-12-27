"""Cầu đang có khi tìm phương án tuyến (CCR-020): đoạn nào thuộc cầu và phương án có làm cầu xê dịch hay không."""

from dataclasses import dataclass
from math import ceil, hypot

import numpy as np

from app.drawing.corridor import edges_at
from app.drawing.geometry import elev_at, point_at
from app.drawing.models import RoadModel
from app.drawing.pipeline import LocalStorage
from app.infra import store
from app.infra.declare import extent
from app.infra.long_section import station_of
from app.infra.models import Bridge

STEP = 10.0  # khoảng cách các điểm trên cầu phải giữ nguyên (m)
TOLERANCE = 0.01


@dataclass(frozen=True)
class HeldBridge:
    """`start`, `end` gồm cả cầu dẫn, là lý trình trên `road`."""

    id: str
    road: RoadModel
    deck: float  # lý trình đầu cầu, không kể cầu dẫn
    start: float
    end: float

    def stations(self) -> list[float]:
        count = max(1, ceil((self.end - self.start) / STEP))
        return [*np.linspace(self.start, self.end, count + 1).tolist(), self.deck]

    def station_on(self, model: RoadModel, sta: float) -> float:
        """Lý trình trên phương án của điểm gần nhất với điểm `sta` của tuyến gốc."""
        first = model.alignment.start_station
        last = model.alignment.horizontal[-1].sta_start + model.alignment.horizontal[-1].length
        found = station_of(model, point_at(self.road, sta), min(max(sta, first), last))
        return min(max(found, first), last)

    def stretch_on(self, model: RoadModel) -> tuple[float, float]:
        if model is self.road:
            return self.start, self.end
        a, b = self.station_on(model, self.start), self.station_on(model, self.end)
        return min(a, b), max(a, b)

    def drift(self, model: RoadModel) -> tuple[float, float]:
        """Độ lệch lớn nhất của cầu trên mặt bằng và về cao độ (m), xét cả tim và hai mép."""
        plan = height = 0.0
        for sta in self.stations():
            new = self.station_on(model, sta)
            (x0, y0), (x1, y1) = point_at(self.road, sta), point_at(model, new)
            plan = max(plan, hypot(x1 - x0, y1 - y0))
            rise = elev_at(model, new) - elev_at(self.road, sta)
            height = max(height, abs(rise))
            for (w0, d0), (w1, d1) in zip(edges_at(self.road, sta) or [], edges_at(model, new) or [], strict=False):
                plan, height = max(plan, abs(w1 - w0)), max(height, abs(rise + d1 - d0))
        return plan, height


def held_bridges(local: LocalStorage, key: str, revision: str, road: RoadModel) -> tuple[str | None, list[HeldBridge]]:
    """Phiên bản cầu và các cầu nằm đúng trên phiên bản tuyến này.

    Phiên bản cầu khác None mà danh sách rỗng nghĩa là dự án có cầu nhưng không biết cầu nằm ở đâu trên tuyến: cầu tải
    lên bằng tệp, cầu đã được đặt sang chỗ khác, hoặc tuyến đã đổi sau khi khai báo.
    """
    try:
        current = store.current(local, key)
        design = store.load(local, key, revision=current)
    except FileNotFoundError:
        return None, []
    bridges = [s for s in design.structures if isinstance(s, Bridge)]
    if not bridges:
        return None, []
    record = store.declaration(local, key)
    placed = store.load(local, key, placed=True, revision=current)
    if record is None or record.road_revision != revision or placed.alignments != design.alignments:
        return current, []
    return current, [HeldBridge(b.id, road, b.sta_from, *extent(b)) for b in bridges]
