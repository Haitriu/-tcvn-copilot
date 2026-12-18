"""S1-08: kinh tuyến trục của CRS so với tỉnh thật, thay phép thử khung bao thô."""

import csv
import json
from pathlib import Path

import pytest
from app.drawing import pipeline
from app.drawing.geo.provinces import ProvinceChecker, ProvinceDataError, central_meridian
from app.drawing.models import Project
from app.drawing.samples import build_model
from app.drawing.sketch import Sketch
from sqlalchemy.orm import Session

TABLE = Path(__file__).resolve().parents[2] / "docs/research/S1-06-vn2000.csv"


def _pcode(name: str) -> str:
    with TABLE.open(encoding="utf-8", newline="") as stream:
        return next(r["boundary_hdx_pcode"] for r in csv.DictReader(stream) if r["province"] == name)


def _square(west: float, south: float, east: float, north: float) -> dict:
    ring = [[west, south], [east, south], [east, north], [west, north], [west, south]]
    return {"type": "Polygon", "coordinates": [ring]}


# Hai tỉnh dựng giả, ghép khít theo kinh độ 105,85. Chỉ tên và mã lấy từ bảng thật của S1-06.
HA_NOI = ("Thành phố Hà Nội", (105.70, 20.90, 105.85, 21.10))
BAC_NINH = ("Bắc Ninh", (105.85, 20.90, 106.10, 21.10))


def _boundaries(tmp_path: Path, *, key: str = "adm1_pcode", pcode: str | None = None) -> Path:
    features = [
        {
            "type": "Feature",
            "properties": {key: pcode if (pcode and name == HA_NOI[0]) else _pcode(name), "adm1_name": name},
            "geometry": _square(*box),
        }
        for name, box in (HA_NOI, BAC_NINH)
    ]
    path = tmp_path / "ranh_gioi.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": features}), encoding="utf-8")
    return path


def _checker(tmp_path: Path, **kwargs) -> ProvinceChecker:
    return ProvinceChecker.load(_boundaries(tmp_path, **kwargs), TABLE)


def test_central_meridian_of_known_and_unusable_crs() -> None:
    assert central_meridian("EPSG:5897") == pytest.approx(105.0)
    assert central_meridian("EPSG:5898") == pytest.approx(108.0)
    assert central_meridian("EPSG:4326") is None
    assert central_meridian("khong-phai-crs") is None


def test_mismatch_is_detected_inside_the_province_only(tmp_path: Path) -> None:
    checker = _checker(tmp_path)
    inland = (105.78, 21.00)
    assert checker.province_at(*inland).name == HA_NOI[0]
    assert checker.mismatch("EPSG:5897", *inland) is None  # Hà Nội ghi 105°00′
    wrong = checker.mismatch("EPSG:5898", *inland)
    assert (wrong.province, wrong.expected_deg, wrong.actual_deg) == (HA_NOI[0], 105.0, 108.0)
    # Bắc Ninh ghi 107°00′: cùng CRS 105° ở đó thì lệch, đúng bảng.
    assert checker.mismatch("EPSG:5897", 105.95, 21.00).expected_deg == 107.0
    assert checker.mismatch("EPSG:5898", 120.0, 0.0) is None  # ngoài mọi tỉnh trong lớp
    assert checker.mismatch("EPSG:4326", *inland) is None


def test_pcode_formats_are_normalized_and_property_name_can_be_chosen(tmp_path: Path) -> None:
    assert _checker(tmp_path, pcode=_pcode(HA_NOI[0]).replace(".", "").lower()).provinces
    boundaries = _boundaries(tmp_path, key="ma_tinh")
    assert ProvinceChecker.load(boundaries, TABLE, pcode_property="ma_tinh").provinces
    with pytest.raises(ProvinceDataError):
        ProvinceChecker.load(boundaries, TABLE)  # không có khóa mã tỉnh mặc định


@pytest.mark.parametrize("bad", ["khong-co", ""])
def test_unknown_province_or_broken_files_are_rejected(tmp_path: Path, bad: str) -> None:
    with pytest.raises(ProvinceDataError, match="không khớp bảng"):
        _checker(tmp_path, pcode=bad or "VNM.999")
    broken = tmp_path / "hong.geojson"
    broken.write_text("{hỏng", encoding="utf-8")
    with pytest.raises(ProvinceDataError):
        ProvinceChecker.load(broken, TABLE)
    with pytest.raises(ProvinceDataError):
        ProvinceChecker.load(_boundaries(tmp_path), tmp_path / "khong-co.csv")


def _run(tmp_path: Path, crs: str, points: list[list[float]], checker: ProvinceChecker | None):
    store = pipeline.LocalStorage(tmp_path / "store")
    project = Project(**(build_model().project.model_dump() | {"crs": crs}))
    key = pipeline.create(store, project)
    sketch = Sketch(source="map", points=points, confirmed=True, lanes=2, lane_width=3.75, z_start=7, z_end=8)
    revision = pipeline.upload(store, key, "s.json", sketch.model_dump_json().encode(), sketch=True)
    return pipeline.process_project(store, key, revision, provinces=checker)


def _crs_findings(result: pipeline.Result) -> list[str]:
    return [v.explanation for v in result.violations if v.rule_id == "G-CRS"]


ROUTE_HA_NOI = [[105.75, 21.00], [105.80, 21.00]]


def test_wrong_zone_inland_is_flagged_and_right_zone_is_not(tmp_path: Path) -> None:
    checker = _checker(tmp_path)
    right = _run(tmp_path / "a", "EPSG:5897", ROUTE_HA_NOI, checker)
    assert _crs_findings(right) == []
    wrong = _run(tmp_path / "b", "EPSG:5898", ROUTE_HA_NOI, checker)
    text = _crs_findings(wrong)
    assert text and "108°" in text[0] and "105°" in text[0] and HA_NOI[0] in text[0]
    assert "Cảnh báo sơ bộ" in text[0]
    assert not any("chưa có ranh giới tỉnh" in w for w in wrong.model.source.warnings)


def test_without_boundaries_behaviour_is_unchanged(tmp_path: Path) -> None:
    result = _run(tmp_path, "EPSG:5898", ROUTE_HA_NOI, None)
    assert _crs_findings(result) == []
    assert any("chưa có ranh giới tỉnh" in w for w in result.model.source.warnings)


def test_route_through_two_provinces_flags_only_the_mismatching_part_and_says_it_is_not_automatically_wrong(
    tmp_path: Path,
) -> None:
    checker = _checker(tmp_path)
    crossing = [[105.80, 21.00], [105.95, 21.00]]  # từ Hà Nội (105°) sang Bắc Ninh (107°)
    result = _run(tmp_path, "EPSG:5897", crossing, checker)
    found = _crs_findings(result)
    assert len(found) == 1 and "Bắc Ninh" in found[0]
    assert any("nhiều tỉnh" in w and "không tự động là lỗi" in w for w in result.model.source.warnings)


def test_crs_without_a_central_meridian_is_reported_not_guessed(tmp_path: Path) -> None:
    checker = _checker(tmp_path)
    result = _run(tmp_path, "EPSG:3857", ROUTE_HA_NOI, checker)
    assert _crs_findings(result) == []
    assert any("kinh tuyến trục" in w for w in result.model.source.warnings)


def test_job_payload_enables_the_check(tmp_path: Path, db: Session) -> None:
    store = pipeline.LocalStorage(tmp_path / "store")
    project = Project(**(build_model().project.model_dump() | {"crs": "EPSG:5898"}))
    key = pipeline.create(store, project)
    sketch = Sketch(source="map", points=ROUTE_HA_NOI, confirmed=True, lanes=2, lane_width=3.75, z_start=7, z_end=8)
    revision = pipeline.upload(store, key, "s.json", sketch.model_dump_json().encode(), sketch=True)
    payload = {
        "root": str(store.root),
        "project_id": key,
        "revision": revision,
        "province_boundaries": str(_boundaries(tmp_path)),
        "province_table": str(TABLE),
    }
    pipeline.check_job(db, payload)
    assert _crs_findings(pipeline.result_for(store, key))
