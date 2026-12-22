"""Đọc PDF dài không được giữ lại đối tượng của các trang đã đọc xong."""

from pathlib import Path

import pymupdf
import pytest
from app.ingest.extract import extract


def test_pages_already_read_are_released(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from pdfplumber.page import Page

    path = tmp_path / "dai.pdf"
    with pymupdf.open() as doc:
        for number in range(4):
            doc.new_page().insert_text((72, 72), f"Noi dung rieng cua trang thu {'abcd'[number]}")
        doc.save(path)

    seen: list[Page] = []
    find_tables = Page.find_tables

    def spy(page: Page, *args, **kwargs):
        # Đến lượt trang này thì mọi trang trước phải đã nhả danh sách ký tự, nét vẽ.
        assert not [p.page_number for p in seen if hasattr(p, "_objects")]
        seen.append(page)
        return find_tables(page, *args, **kwargs)

    monkeypatch.setattr(Page, "find_tables", spy)
    raw = extract(path)
    assert raw.page_count == len(seen) == 4
    assert [e.text[-1] for e in raw.elements] == ["a", "b", "c", "d"]
