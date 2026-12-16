import json
from pathlib import Path

import pytest
from app.drawing.archive import build, verify
from openpyxl import load_workbook


def test_archive(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[2]
    assert build(repo, tmp_path, "demo") == 686
    raw = tmp_path / "raw/demo/osm_roads.geojson"
    assert raw.read_bytes() == (repo / "samples/drawing/osm_roads.geojson").read_bytes()
    folder = tmp_path / "normalized/demo"
    roads = folder / "roads.jsonl"
    features = json.loads(raw.read_bytes())["features"]
    for line in roads.read_text().splitlines():
        item = json.loads(line)
        assert features[item["feature_index"]]["properties"]["osm_id"] == item["osm_id"]
    workbook = load_workbook(folder / "comparison.xlsx", read_only=True)
    assert workbook["conflicts"].max_row == 7
    assert workbook["thresholds"].max_row == 58
    workbook.close()
    with pytest.raises(FileExistsError):
        build(repo, tmp_path, "demo")
    for path in (roads, raw):
        saved = path.read_bytes()
        path.write_bytes(saved + b" ")
        with pytest.raises(ValueError, match="SHA-256"):
            verify(tmp_path, "demo")
        path.write_bytes(saved)
    assert verify(tmp_path, "demo") == 686


@pytest.mark.parametrize("batch", ["../outside", "..", ""])
def test_invalid_batch(tmp_path: Path, batch: str) -> None:
    with pytest.raises(ValueError):
        verify(tmp_path, batch)
