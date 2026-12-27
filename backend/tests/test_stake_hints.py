"""Gợi ý chỗ đáng ngờ trong bảng cọc: chỉ đúng chỗ, và im lặng khi bảng đúng."""

import pytest
from app.drawing.parsers.stake_hints import odd_levels, table_hints

STA = [0, 20, 40, 60, 73.4, 80, 100, 120, 140, 160, 180, 200, 220, 240, 260]
ROWS = [(float(s), round(5 + 0.03 * s - 0.0001 * s * s, 2)) for s in STA]
X = [100 + 1.4 * s for s in STA]
STEPS = [((a + b) / 2, round(t - s, 2)) for a, b, s, t in zip(X, X[1:], STA, STA[1:], strict=False)]


def _found(rows, x=X, steps=STEPS) -> list[tuple[int, str]]:
    return [(h.row, h.kind) for h in table_hints(rows, x, steps)]


def _with(changes: dict) -> list:
    return [changes.get(i, row) for i, row in enumerate(ROWS)]


def test_a_correct_table_has_no_hints() -> None:
    assert _found(ROWS) == []
    # Đổi dốc gắt nhưng thật, và ô trống, không phải là chỗ đáng ngờ.
    assert odd_levels([(20.0 * i, z) for i, z in enumerate([0, 0.4, 0.8, 1.2, 0.8, 0.4, 0])]) == []
    assert _found(_with({3: (60.0, None), 8: (None, 7.24)})) == []


@pytest.mark.parametrize(
    "wrong", [{6: 700.0}, {6: 1.0}, {5: 736.0, 6: 700.0, 7: 716.0}, {2: 2.04, 10: 716.0}, {0: 1.0}]
)
def test_misread_levels_are_pointed_out_and_their_neighbours_are_not(wrong: dict) -> None:
    rows = _with({i: (ROWS[i][0], z) for i, z in wrong.items()})
    assert _found(rows) == [(i, "row") for i in wrong]


def test_a_mostly_wrong_table_gets_no_single_hints() -> None:
    assert odd_levels([(s, z if i % 2 else z * 100) for i, (s, z) in enumerate(ROWS)]) == []


def test_a_chainage_off_its_place_on_paper_is_pointed_out_once() -> None:
    hints = table_hints(_with({8: (740.0, ROWS[8][1])}), X, STEPS)
    assert [(h.row, h.kind) for h in hints] == [(8, "row")]
    assert "khoảng 140 m" in hints[0].text


def test_a_lost_column_is_pointed_out() -> None:
    def without(*gone: int):
        return [r for i, r in enumerate(ROWS) if i not in gone], [v for i, v in enumerate(X) if i not in gone]

    rows, x = without(7)
    hints = table_hints(rows, x, STEPS)
    assert [(h.row, h.kind) for h in hints] == [(6, "after")] and "thiếu 1 cọc" in hints[0].text
    assert _found(*without(0)) == [(0, "before")]
    assert _found(*without(len(X) - 1)) == [(len(X) - 2, "after")]


def test_a_partial_distance_that_disagrees() -> None:
    def step(at: int, value: float) -> list:
        return [(x, value if i == at else v) for i, (x, v) in enumerate(STEPS)]

    # Chính số khoảng lẻ đọc sai (thừa chữ số): hai lý trình khớp khoảng cách trên giấy nên không báo nhầm.
    assert _found(ROWS, steps=step(7, 720.0)) == []
    # Khoảng lẻ nhỏ hơn hiệu hai lý trình: có thể còn một cọc ở giữa.
    assert _found(ROWS, steps=step(7, 6.6)) == [(7, "after")]
