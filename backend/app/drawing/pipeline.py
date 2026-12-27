"""Mỗi lần tải lên có thư mục riêng để job cũ không ghi đè kết quả mới."""

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

from pydantic import BaseModel
from rasterio.errors import RasterioIOError
from shapely.errors import GEOSException
from sqlalchemy import Engine, update
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.documents.storage import LocalFileStorage
from app.drawing import index
from app.drawing.checks import GeoContext, evaluate
from app.drawing.checks.geographic import row_polygon
from app.drawing.corridor import XYZ, build_corridor, corridor_origin
from app.drawing.geo import DEFAULT_DEM, DEM, SAMPLE_DIR, KmPost, alignment_geojson
from app.drawing.geo.provinces import ProvinceChecker
from app.drawing.models import (
    Conclusion,
    LineString,
    Project,
    ProjectSettings,
    RoadModel,
    RuleMode,
    RuleOutcome,
    Violation,
    conclude,
    same_settings,
    with_settings,
)
from app.drawing.parsers.dxf import DEFAULT_LAYER, DxfPlacement, parse_dxf
from app.drawing.parsers.ifc import parse_ifc
from app.drawing.parsers.landxml import parse_landxml
from app.drawing.rules import load_rules, rules_path
from app.drawing.sketch import Sketch, build_sketch
from app.drawing.supplement import Supplement, apply_supplement
from app.jobs import queue
from app.jobs.errors import format_job_error
from app.jobs.models import Job
from app.jobs.registry import job_handler
from app.site import LocalSiteProvider, SiteProvider
from app.site.package import OsmLayer

JOB_KIND = "drawing_check"


class Storage(Protocol):
    def read(self, key: str) -> bytes: ...
    def write(self, key: str, data: bytes) -> None: ...


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.storage = LocalFileStorage(root)

    def read(self, key: str) -> bytes:
        return (self.root / key).read_bytes()

    def write(self, key: str, data: bytes) -> None:
        with self.storage.stage() as (stream, publish):
            stream.write(data)
            publish(self.root / key)


class FakeStorage:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    def read(self, key: str) -> bytes:
        if key not in self.files:
            raise FileNotFoundError(key)
        return self.files[key]

    def write(self, key: str, data: bytes) -> None:
        self.files[key] = data


class Upload(BaseModel):
    filename: str
    contains_xml_markup: bool

    sketch: bool = False
    # Mô hình tuyến do hệ thống dựng và người dùng đã xác nhận (phương án được áp dụng, bình đồ PDF).
    road_model: bool = False
    # Nét DXF người dùng chọn làm tim tuyến; bỏ trống thì dùng cả lớp TIM_TUYEN. Với IFC và LandXML, `part` là thứ tự tuyến.
    layer: str | None = None
    part: int | None = None
    # Chỗ đặt bản vẽ dùng tọa độ cục bộ.
    place: DxfPlacement | None = None
    # Mặt cắt, trắc dọc người dùng khai vì bản vẽ không ghi.
    supplement: Supplement | None = None

    @property
    def processable(self) -> bool:
        return self.sketch or self.road_model or self.is_dxf or self.is_ifc or self.contains_xml_markup

    @property
    def is_dxf(self) -> bool:
        return self.filename.lower().endswith(".dxf")

    @property
    def is_ifc(self) -> bool:
        return self.filename.lower().endswith(".ifc")

    @property
    def input_name(self) -> str:
        if self.sketch or self.road_model:
            return "input.json"
        return "input.dxf" if self.is_dxf else "input.ifc" if self.is_ifc else "input.xml"


class Result(BaseModel):
    model: RoadModel
    violations: list[Violation]
    centerline: LineString
    km_posts: list[KmPost]
    origin: XYZ | None = None
    mode: RuleMode = "demo"
    outcomes: list[RuleOutcome] = []
    conclusion: Conclusion = "no_basis"

    def visible(self, include_info: bool) -> list[Violation]:
        return [v for v in self.violations if include_info or v.severity != "info"]


def create(store: Storage, project: Project) -> str:
    key = uuid4().hex
    store.write(f"{key}/project.json", project.model_dump_json().encode())
    return key


def project_for(store: Storage, key: str) -> Project:
    if not re.fullmatch("[0-9a-f]{32}", key):
        raise FileNotFoundError(key)
    return Project.model_validate_json(store.read(f"{key}/project.json"))


def update_settings(store: Storage, key: str, settings: ProjectSettings) -> Project:
    """Đổi phần khai báo. Kết quả đã tính theo khai báo cũ tự hết hiệu lực, xem `result_for`."""
    project = project_for(store, key).model_copy(update=settings.model_dump())
    store.write(f"{key}/project.json", project.model_dump_json().encode())
    return project


def upload(
    store: Storage,
    key: str,
    name: str,
    data: bytes,
    *,
    sketch: bool = False,
    road_model: bool = False,
    attachments: Mapping[str, bytes] | None = None,
    layer: str | None = None,
    part: int | None = None,
    place: DxfPlacement | None = None,
    supplement: Supplement | None = None,
) -> str:
    """Ghi phiên bản mới rồi mới đặt làm hiện hành. `attachments` là tệp truy vết đi kèm (bản gốc, phiếu xác nhận)."""
    revision = uuid4().hex
    for extra, content in (attachments or {}).items():
        store.write(f"{key}/{revision}/{extra}", content)
    info = Upload(
        filename=name,
        sketch=sketch,
        road_model=road_model,
        contains_xml_markup=b"<" in data,
        layer=layer,
        part=part,
        place=place,
        supplement=supplement,
    )
    store.write(f"{key}/{revision}/{info.input_name}", data)
    store.write(f"{key}/{revision}/upload.json", info.model_dump_json().encode())
    store.write(f"{key}/current", revision.encode())
    return revision


def current(store: Storage, key: str) -> str:
    return store.read(f"{key}/current").decode()


def upload_info(store: Storage, key: str, revision: str) -> Upload:
    return Upload.model_validate_json(store.read(f"{key}/{revision}/upload.json"))


def restore(store: Storage, key: str, revision: str) -> None:
    """Đặt lại phiên bản cũ làm hiện hành. Không xóa phiên bản nào."""
    if not re.fullmatch("[0-9a-f]{32}", revision):
        raise FileNotFoundError(revision)
    upload_info(store, key, revision)
    store.write(f"{key}/current", revision.encode())


def read_model(store: Storage, key: str, revision: str) -> RoadModel:
    """Đọc bản vẽ của một phiên bản thành mô hình tuyến, không ghi gì vào kho."""
    project = project_for(store, key)
    info = upload_info(store, key, revision)
    data = store.read(f"{key}/{revision}/{info.input_name}")
    model = read_input(info, data, project)
    return apply_supplement(model, info.supplement) if info.supplement else model


def read_input(info: Upload, data: bytes, project: Project) -> RoadModel:
    if info.road_model:
        model = RoadModel.model_validate_json(data)
        return model.model_copy(update={"project": with_settings(model.project, project)})
    if info.sketch:
        model = build_sketch(Sketch.model_validate_json(data), project)
    elif info.is_dxf:
        model = parse_dxf(data, project, layer=info.layer or DEFAULT_LAYER, part=info.part, place=info.place)
    elif info.is_ifc:
        model = parse_ifc(data, project, part=info.part, place=info.place)
    else:
        model = parse_landxml(data, project, part=info.part, place=info.place)
    model.source.file = info.filename
    return model


def result_for(store: Storage, key: str) -> Result:
    """Kết quả của phiên bản hiện hành. Tính theo khai báo cũ (tốc độ, cấp đường...) thì coi như chưa có kết quả."""
    revision = current(store, key)
    result = Result.model_validate_json(store.read(f"{key}/{revision}/result.json"))
    if not same_settings(result.model.project, project_for(store, key)):
        raise FileNotFoundError("Kết quả tính theo khai báo cũ của dự án.")
    return result


def corridor_for(store: Storage, key: str) -> tuple[bytes, XYZ]:
    directory = f"{key}/{current(store, key)}"
    result = Result.model_validate_json(store.read(f"{directory}/result.json"))
    if result.origin is None:
        raise FileNotFoundError("Chưa dựng được thân đường.")
    return store.read(f"{directory}/corridor.glb"), result.origin


DEFAULT_SITE = SAMPLE_DIR / "site.json"


def _collection(provider: SiteProvider, layer: OsmLayer) -> dict | None:
    """Lớp không có trong gói thì None, để G-CROSS báo thiếu lớp thay vì coi như không có đối tượng."""
    features = provider.read_osm(layer)
    return None if features is None else {"type": "FeatureCollection", "features": list(features)}


def process_project(
    store: Storage,
    key: str,
    revision: str,
    *,
    dem_path: Path = DEFAULT_DEM,
    mode: RuleMode = "demo",
    site: SiteProvider | None = None,
    provinces: ProvinceChecker | None = None,
) -> Result:
    project = project_for(store, key)
    directory = f"{key}/{revision}"
    model = read_model(store, key, revision)
    rules = load_rules(rules_path(project.road_class), allow_unverified=True)
    if not any(str(project.design_speed_kmh) in rule.thresholds for rule in rules):
        model.source.warnings.append(f"Không có ngưỡng cho tốc độ {project.design_speed_kmh} km/h.")
    length = sum(e.length for e in model.alignment.horizontal)
    # Giới hạn số mặt cắt trong bộ nhớ với tuyến dài, vẫn giữ cọc mỗi 100 m.
    step = max(5, length / 50_000)
    if step > 5:
        model.source.warnings.append(f"Tuyến dài, tăng bước lấy mẫu đoạn thẳng lên {step:g} m.")
    centerline, posts = alignment_geojson(model, step)
    site = site or LocalSiteProvider(DEFAULT_SITE)
    ctx = GeoContext(
        waterways=_collection(site, "waterways"),
        roads=_collection(site, "roads"),
        step=step,
        provinces=provinces,
    )
    # Vùng phủ lấy từ manifest của gói hiện trạng, không ghi cứng trong mã.
    if any(not site.manifest.contains(x, y) for x, y in centerline.coordinates):
        ctx.site_covers = False
        model.source.warnings.append(f"G-CROSS thiếu dữ liệu ngoài vùng phủ của gói hiện trạng {site.manifest.package_id}.")
    try:
        boundary = store.read(f"{key}/row.geojson")
        ctx.row = row_polygon(boundary)
        data_info = json.loads(boundary)
        ctx.check_centerline = data_info.get("type") == "Feature" and data_info.get("properties") == {
            "check_centerline": True
        }
        store.write(f"{directory}/row.geojson", boundary)
    except FileNotFoundError:
        pass
    except (GEOSException, ValueError):
        model.source.warnings.append("Không đọc được ranh giới mặt bằng GeoJSON.")
    origin = None
    if len(model.alignment.vertical) >= 2 and model.typical_sections:
        try:
            dem = DEM(dem_path)
        except (RasterioIOError, OSError, ValueError):
            model.source.warnings.append("Không đọc được DEM, bỏ qua đối chiếu cao độ.")
            dem = None
        glb, ctx.cut_fill = build_corridor(model, dem, step)
        origin = corridor_origin(model)
        store.write(f"{directory}/corridor.glb", glb)
        store.write(f"{directory}/cut_fill.json", json.dumps(ctx.cut_fill, allow_nan=False).encode())
    else:
        model.source.warnings.append("Thiếu trắc dọc hoặc mặt cắt, chưa dựng được thân đường.")
    violations, outcomes = evaluate(model, rules, mode=mode, geo_context=ctx)
    skipped = sum(o.status == "insufficient_data" and o.reason == "Luật chưa được xác minh." for o in outcomes)
    if mode == "verified":
        model.source.warnings.append(
            f"Chế độ đã duyệt: bỏ qua {skipped} luật chưa xác minh. Kết quả chỉ gồm luật có căn cứ đã duyệt."
        )
    result = Result(
        model=model,
        violations=violations,
        centerline=centerline,
        km_posts=posts,
        origin=origin,
        mode=mode,
        outcomes=outcomes,
        conclusion=conclude(outcomes),
    )
    store.write(f"{directory}/result.json", result.model_dump_json().encode())
    return result


@job_handler(JOB_KIND)
def check_job(_db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    store = LocalStorage(Path(payload["root"]))
    result = process_project(
        store,
        payload["project_id"],
        payload["revision"],
        dem_path=Path(payload.get("dem_path") or DEFAULT_DEM),
        mode="verified" if payload.get("mode") == "verified" else "demo",
        site=LocalSiteProvider(Path(payload["site_manifest"])) if payload.get("site_manifest") else None,
        provinces=(
            ProvinceChecker.load(Path(payload["province_boundaries"]), Path(payload["province_table"]))
            if payload.get("province_boundaries") and payload.get("province_table")
            else None
        ),
    )
    index.finish_run(_db, payload.get("run_id"), result.conclusion)
    return {
        "mode": result.mode,
        "conclusion": result.conclusion,
        "violations": len(result.visible(False)),
        "info": sum(v.severity == "info" for v in result.violations),
    }


def run_pending(engine: Engine, job_id: int) -> None:
    """Sau khi gửi phản hồi, chỉ nhận đúng job này nếu worker chưa nhận."""
    with Session(engine, expire_on_commit=False) as db:
        now = utcnow()
        claimed = db.execute(
            update(Job)
            .where(Job.id == job_id, Job.kind == JOB_KIND, Job.status == "queued")
            .values(
                status="running",
                started_at=now,
                locked_at=now,
                locked_by="drawing",
                attempts=Job.attempts + 1,
            )
        )
        if claimed.rowcount != 1:
            return
        job = db.get(Job, job_id)
        db.commit()
        try:
            result = check_job(db, job.payload)
            queue.complete(db, job, result)
        except Exception as exc:  # noqa: BLE001 — ghi lỗi handler vào Job như worker
            db.rollback()
            queue.fail(db, job, format_job_error(exc))
        db.commit()
