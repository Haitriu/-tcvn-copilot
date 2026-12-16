from io import BytesIO

import pytest
from app.drawing.checks import run_checks
from app.drawing.report import build_report_xlsx, format_station
from app.drawing.rules import load_rules
from app.drawing.samples import build_model
from openpyxl import load_workbook


@pytest.mark.parametrize("count,review", [(0, False), (8, True), (8, False)])
def test_sheet(count: int, review: bool) -> None:
    rules = load_rules(allow_unverified=True)
    if not review:
        for rule in rules:
            rule.verified_by = "QA"
    items = run_checks(build_model(clean=count == 0), rules, allow_unverified=review)
    wb = load_workbook(BytesIO(build_report_xlsx(items)))
    rows = list(wb.active.values)
    if review:
        assert "ngưỡng chưa xác minh" in rows.pop(0)[0]
    assert rows.pop(0) == (
        "Mã",
        "Luật",
        "Mức",
        "Lý trình từ",
        "Đến",
        "Đo được",
        "Yêu cầu",
        "Đơn vị",
        "Văn bản",
        "Điều/mục",
        "Bảng",
        "Độ tin cậy",
        "Diễn giải",
    )
    assert len(rows) == len(items) == count
    for row, v in zip(rows, items, strict=True):
        assert row[:4] == (v.id, v.rule_id, v.severity, format_station(v.sta_from))
        assert row[6] == f"{v.required.op} {v.required.value:g}"
        assert row[-2:] == (v.confidence, v.explanation)
    wb.close()


def test_station() -> None:
    assert [format_station(s) for s in (0, 999.99, 1000, 2350)] == [
        "Km 0+000",
        "Km 1+000",
        "Km 1+000",
        "Km 2+350",
    ]
