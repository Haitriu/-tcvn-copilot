"""Checks for the draft evidence inventory, not for technical compliance."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "docs/drawing/research/g3-03"


def test_each_research_question_has_a_separate_pending_card():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    expected = {f"case-{n:02}.md" for n in range(1, 7)}
    assert {p.name for p in ROOT.glob("case-*.md")} == expected
    assert set(re.findall(r"\]\((case-\d{2}\.md)\)", readme)) == expected
    for path in sorted(expected):
        card = (ROOT / path).read_text(encoding="utf-8")
        assert f"nhóm {int(path[5:7])}." in card
        assert "**Trạng thái phiếu:** Chờ đối chiếu bản gốc." in card
        assert "## Cần làm rõ" in card
        assert "## Bằng chứng được phép" in card
        assert "**Phân loại của chuyên gia:** Chưa ghi." in card
        assert "**Kết luận:** Chưa có." in card


def test_catalog_links_are_labeled_as_metadata_only():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "Trang danh mục không chứng minh một ngưỡng hay phạm vi của hồ sơ cụ thể." in readme
    assert "source" in readme and "received_at" in readme and "SHA-256" in readme
