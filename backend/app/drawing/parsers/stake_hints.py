"""Chỉ ra chỗ đáng ngờ trong bảng cọc trắc dọc đọc dở, để người dùng biết nên so chỗ nào với bản vẽ trước.

Chỉ là gợi ý: không sửa số nào. Bảng không có gợi ý vẫn có thể sai. Các mức dưới đây là tham số dò lỗi đọc,
không phải ngưỡng tiêu chuẩn.
"""

from itertools import pairwise
from typing import Literal

import numpy as np
from pydantic import BaseModel

type Rows = list[tuple[float | None, float | None]]

_BREAK = 0.05  # đổi dốc quá mức này ngay tại một cọc thì nghi đọc sai số
_LEAST = 0.1  # m
_ROUNDING = 0.06  # m, hai lý trình làm tròn và một khoảng lẻ làm tròn


class StakeHint(BaseModel):
    row: int  # cọc thứ mấy trong bảng, tính từ 0
    kind: Literal["row", "before", "after"]  # chính cọc này, hoặc có thể thiếu cọc ngay trước, ngay sau nó
    text: str


def odd_levels(rows: Rows) -> list[StakeHint]:
    """Cao độ nhô hẳn khỏi các cọc hai bên, thường do mất dấu phẩy hoặc nhầm chữ số."""
    known = [(i, s, z) for i, (s, z) in enumerate(rows) if s is not None and z is not None]
    # Lý trình đọc sai làm hỏng phép so, nên chỉ so khi lý trình tăng dần.
    known = [k for n, k in enumerate(known) if all(k[1] > o[1] for o in known[max(0, n - 1) : n])]
    index, sta, elev = (
        (np.array(v, dtype=float) for v in zip(*known, strict=True)) if known else (np.empty(0),) * 3
    )
    # Nhiều số mất dấu phẩy đứng liền nhau thì che cho nhau, nên bỏ trước các số sai cả độ lớn theo trung vị quanh nó.
    gross = []
    for i in range(len(index)):
        near = slice(max(0, i - 3), i + 4)
        far = float(np.abs(sta[near] - sta[i]).max())
        if len(index) >= 7 and abs(elev[i] - np.median(elev[near])) > max(2, 0.15 * far):
            gross.append(i)
    odd = list(gross)
    keep = np.delete(np.arange(len(index)), gross)
    if len(odd) > max(2, len(index) // 4):
        return []

    def excess(at: np.ndarray) -> np.ndarray:
        s, z = sta[at], elev[at]
        before, after = s[1:-1] - s[:-2], s[2:] - s[1:-1]
        span = before * after / (before + after)
        off = np.abs(z[1:-1] - (z[:-2] * after + z[2:] * before) / (before + after))
        return np.concatenate([[0], np.maximum(0, off - np.maximum(_LEAST, _BREAK * span)), [0]])

    # Bỏ lần lượt cọc mà thiếu nó thì phần còn lại trơn nhất. Bỏ quá phần tư bảng thì cả bảng đáng ngờ, không gợi ý lẻ.
    while len(keep) >= 4 and (now := excess(keep)).max() > 0:
        worst = int(np.argmax(now))
        near = [i for i in range(worst - 1, worst + 2) if 0 <= i < len(keep)]
        drop = min(near, key=lambda i: excess(np.delete(keep, i)).sum())
        odd.append(int(keep[drop]))
        keep = np.delete(keep, drop)
        if len(odd) > max(2, len(index) // 4):
            return []
    return [
        StakeHint(
            row=int(index[i]), kind="row", text="Cao độ này lệch hẳn các cọc hai bên. Hãy so lại với bản vẽ."
        )
        for i in sorted(odd)
    ]


def odd_places(rows: Rows, x: list[float]) -> list[StakeHint]:
    """Lý trình không khớp vị trí của cột trên giấy, vì cột đặt theo tỉ lệ ngang của bản vẽ."""
    known = [(i, x[i], s) for i, (s, _) in enumerate(rows) if s is not None]
    if len(known) < 5:
        return []
    index, at, sta = (np.array(v, dtype=float) for v in zip(*known, strict=True))
    # Độ dốc trung vị của mọi cặp cách nhau nửa bảng: vài số sai không kéo lệch được.
    half = len(at) // 2
    scale = float(np.median((sta[half:] - sta[: len(sta) - half]) / (at[half:] - at[: len(at) - half])))
    off = sta - scale * at
    off -= np.median(off)
    # Chữ có thể bị đẩy sang bên cho khỏi chồng nhau, nên cho phép lệch vài mm trên giấy.
    allowed = max(8.0, 0.6 * float(np.median(np.diff(x)))) * abs(scale)
    bad = np.flatnonzero(np.abs(off) > allowed)
    if len(bad) > max(2, len(at) // 4):
        return []
    return [
        StakeHint(
            row=int(index[i]),
            kind="row",
            text=f"Lý trình này không khớp vị trí cột trên giấy (khoảng {sta[i] - off[i]:.0f} m). Hãy so lại với bản vẽ.",
        )
        for i in bad
    ]


def lost_stakes(rows: Rows, x: list[float], steps: list[tuple[float, float]]) -> list[StakeHint]:
    """Chỗ có thể sót cả cột, dựa vào dòng khoảng cách lẻ: mỗi số của dòng đó nằm giữa hai cọc liền nhau."""
    hints = []
    spacing = float(np.median(np.diff(x)))
    known = [(at, s) for at, (s, _) in zip(x, rows, strict=True) if s is not None]
    scale = (
        float(np.median([(d - b) / (c - a) for (a, b), (c, d) in pairwise(known)])) if len(known) > 1 else 0.0
    )
    for i, ((a, _), (b, _)) in enumerate(pairwise(rows)):
        between = [v for at, v in steps if x[i] < at < x[i + 1]]
        if len(between) > 1:
            text = f"Bản vẽ ghi {len(between)} khoảng lẻ giữa cọc này và cọc sau, có thể thiếu {len(between) - 1} cọc ở đây."
        elif between and a is not None and b is not None and abs(b - a - between[0]) > _ROUNDING:
            paper = scale * (x[i + 1] - x[i])
            if between[0] > b - a and abs(b - a - paper) < abs(between[0] - paper):
                continue  # hai lý trình đúng với khoảng cách trên giấy, chính số khoảng lẻ bị đọc sai
            text = (
                f"Từ cọc này tới cọc sau cách {b - a:.2f} m nhưng bản vẽ ghi khoảng lẻ {between[0]:.2f} m. "
                "Có thể thiếu cọc hoặc một số bị đọc sai."
            )
        else:
            continue
        hints.append(StakeHint(row=i, kind="after", text=text))
    if any(at < x[0] - 0.1 * spacing for at, _ in steps):
        hints.append(StakeHint(row=0, kind="before", text="Có thể thiếu cọc trước cọc này."))
    if any(at > x[-1] + 0.1 * spacing for at, _ in steps):
        hints.append(StakeHint(row=len(rows) - 1, kind="after", text="Có thể thiếu cọc sau cọc này."))
    return hints


def table_hints(rows: Rows, x: list[float], steps: list[tuple[float, float]]) -> list[StakeHint]:
    places = odd_places(rows, x)
    wrong = {h.row for h in places}
    trusted = [(None if i in wrong else s, z) for i, (s, z) in enumerate(rows)]
    found = [*places, *odd_levels(trusted), *lost_stakes(trusted, x, steps)]
    return sorted(found, key=lambda h: (h.row, h.kind == "after"))
