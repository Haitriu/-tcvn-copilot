import csv
import json
from pathlib import Path

import pytest
from app.drawing.archive import FIELDS, build, digest, verify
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


def _batch(tmp_path: Path) -> Path:
    repo = Path(__file__).resolve().parents[2]
    build(repo, tmp_path, "demo")
    return tmp_path


def _rewrite_manifest(root: Path, edit) -> None:
    """Cập nhật manifest cho khớp tệp vừa sửa, để chỉ còn lỗi cần thử."""
    manifest = root / "normalized/demo/manifest.csv"
    with manifest.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        edit(row)
    with manifest.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def _roads_row(row: dict) -> bool:
    return row["normalized_path"].endswith("roads.jsonl")


def test_declared_records_must_match_actual(tmp_path: Path) -> None:
    root = _batch(tmp_path)

    def edit(row: dict) -> None:
        if _roads_row(row):
            row["records"] = str(int(row["records"]) + 5)

    _rewrite_manifest(root, edit)
    with pytest.raises(ValueError, match="khai báo .* thực tế"):
        verify(root, "demo")


def test_broken_json_line_names_file_and_line(tmp_path: Path) -> None:
    root = _batch(tmp_path)
    roads = root / "normalized/demo/roads.jsonl"
    lines = roads.read_text().splitlines()
    lines[2] = lines[2][:-3]
    roads.write_text("\n".join(lines) + "\n")

    def edit(row: dict) -> None:
        if _roads_row(row):
            row["normalized_sha256"] = digest(roads)

    _rewrite_manifest(root, edit)
    with pytest.raises(ValueError, match=r"roads\.jsonl dòng 3"):
        verify(root, "demo")


def test_non_finite_number_is_rejected(tmp_path: Path) -> None:
    root = _batch(tmp_path)
    roads = root / "normalized/demo/roads.jsonl"
    lines = roads.read_text().splitlines()
    item = json.loads(lines[0])
    lines[0] = json.dumps(item | {"length": 1}).replace('"length": 1', '"length": NaN')
    roads.write_text("\n".join(lines) + "\n")

    def edit(row: dict) -> None:
        if _roads_row(row):
            row["normalized_sha256"] = digest(roads)

    _rewrite_manifest(root, edit)
    with pytest.raises(ValueError, match="không hữu hạn"):
        verify(root, "demo")


def test_duplicate_identity_is_rejected(tmp_path: Path) -> None:
    root = _batch(tmp_path)
    roads = root / "normalized/demo/roads.jsonl"
    lines = roads.read_text().splitlines()
    lines.append(lines[0])
    roads.write_text("\n".join(lines) + "\n")

    def edit(row: dict) -> None:
        if _roads_row(row):
            row["normalized_sha256"] = digest(roads)
            row["records"] = str(len(lines))

    _rewrite_manifest(root, edit)
    with pytest.raises(ValueError, match="trùng định danh"):
        verify(root, "demo")


def test_path_outside_batch_is_rejected(tmp_path: Path) -> None:
    root = _batch(tmp_path)
    outside = root / "outside.txt"
    outside.write_text("x")

    def edit(row: dict) -> None:
        if _roads_row(row):
            row["raw_path"] = "../../outside.txt"
            row["raw_sha256"] = digest(outside)

    _rewrite_manifest(root, edit)
    with pytest.raises(ValueError, match="ngoài lô"):
        verify(root, "demo")


def test_symlink_inside_batch_is_rejected(tmp_path: Path) -> None:
    root = _batch(tmp_path)
    (root / "raw/demo/link.geojson").symlink_to(root / "raw/demo/osm_roads.geojson")
    with pytest.raises(ValueError, match="Liên kết"):
        verify(root, "demo")


def test_orphan_file_is_rejected(tmp_path: Path) -> None:
    root = _batch(tmp_path)
    (root / "normalized/demo/leftover.jsonl").write_text("{}\n")
    with pytest.raises(ValueError, match="mồ côi"):
        verify(root, "demo")


def test_missing_declared_file_is_rejected(tmp_path: Path) -> None:
    root = _batch(tmp_path)
    (root / "normalized/demo/roads.jsonl").unlink()
    with pytest.raises(ValueError, match="Sai đường dẫn"):
        verify(root, "demo")


def test_failed_check_does_not_modify_batch(tmp_path: Path) -> None:
    root = _batch(tmp_path)
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    (root / "normalized/demo/leftover.jsonl").write_text("{}\n")
    with pytest.raises(ValueError):
        verify(root, "demo")
    (root / "normalized/demo/leftover.jsonl").unlink()
    assert before == {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
