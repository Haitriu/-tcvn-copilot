import json
import struct
from datetime import date
from io import BytesIO
from pathlib import PurePath
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse
from openpyxl import Workbook
from pydantic import BaseModel, ValidationError
from pyproj.exceptions import ProjError
from shapely.errors import GEOSException
from sqlalchemy.orm import Session

from app.auth.access import Owner, has_room
from app.auth.deps import get_current_user, require_role
from app.auth.models import User
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.drawing import index, pipeline
from app.drawing.checks.geographic import row_polygon
from app.drawing.explain import ExplainOut, explain
from app.drawing.geo import SAMPLE_DIR, KmPost, grid_convergence
from app.drawing.legal_router import project_dossier, project_legal
from app.drawing.models import (
    Conclusion,
    LineString,
    Project,
    ProjectSettings,
    RoadModel,
    RuleMode,
    RuleOutcome,
    Violation,
)
from app.drawing.parsers.dxf import DEFAULT_LAYER, DxfPlacement, DxfPlan, parse_dxf, read_dxf_plan
from app.drawing.parsers.ifc import parse_ifc, read_ifc_plan
from app.drawing.parsers.landxml import parse_landxml, read_landxml_plan
from app.drawing.report import build_report_xlsx
from app.drawing.sketch import Sketch, build_sketch, plan_dxf
from app.jobs.queue import enqueue
from app.llm.base import FakeLLM, LLMError, LLMUnavailable
from app.llm.personal import provider_for

router = APIRouter(prefix="/drawing", tags=["drawing"])

_VIEW = [Depends(require_role("viewer"))]
_WRITE = [Depends(require_role("contributor"))]
_SAMPLE_WARNING = "Dữ liệu minh họa, ngưỡng chưa xác minh."
_DRAWING_FORMATS = {".xml": "landxml", ".dxf": "dxf", ".pdf": "pdf", ".ifc": "ifc"}
_DWG = (
    "Chưa đọc được DWG. Hãy mở bản vẽ bằng phần mềm đã lập nó, chọn Lưu thành (Save As) DXF rồi tải tệp DXF lên. "
    "Giữ tệp DWG gốc để đối chiếu."
)
_LAYER_FORMATS = {".geojson": "geojson", ".kml": "kml"}
_GLB_TRANSFORM = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
_XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

_SETTINGS = Annotated[Settings, Depends(get_settings)]
_UPLOAD = Annotated[UploadFile, File()]


class ProjectCreate(Project):
    road_class: str = "cao_toc"


class ProjectCreated(BaseModel):
    id: str
    project: Project
    warning: str


class UploadResult(BaseModel):
    project_id: str
    filename: str
    format: str
    warnings: list[str]


class ProcessResult(BaseModel):
    project_id: str
    status: Literal["completed", "queued"]
    job_id: int | None = None
    warning: str


class CoverageResult(BaseModel):
    mode: RuleMode
    conclusion: Conclusion
    outcomes: list[RuleOutcome]


class ModelResult(BaseModel):
    model: RoadModel
    centerline: LineString
    km_posts: list[KmPost]
    advisories: list[Violation] = []


@router.get("/projects", dependencies=_VIEW)
def list_projects(
    db: Annotated[Session, Depends(get_db)],
    owner: Owner,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> index.ProjectPage:
    return index.list_projects(db, limit, offset, owner)


@router.get("/projects/{id}/revisions", dependencies=_VIEW)
def list_revisions(id: str, db: Annotated[Session, Depends(get_db)]) -> list[index.RevisionItem]:
    items = index.list_revisions(db, id)
    if items is None:
        raise HTTPException(404, "Không tìm thấy dự án.")
    return items


@router.post("/projects/{id}/revisions/{revision}/restore", status_code=204, dependencies=_WRITE)
def restore_revision(
    id: str, revision: str, settings: _SETTINGS, db: Annotated[Session, Depends(get_db)]
) -> Response:
    """Quay lại một phiên bản cũ. Kết quả đã tính của phiên bản đó dùng lại ngay, không phiên bản nào bị xóa."""
    store = _store(settings, id)
    try:
        pipeline.restore(store, id, revision)
    except FileNotFoundError:
        raise HTTPException(404, "Không tìm thấy phiên bản.") from None
    index.set_current(db, id, revision)
    return Response(status_code=204)


@router.get("/projects/{id}/runs", dependencies=_VIEW)
def list_runs(id: str, db: Annotated[Session, Depends(get_db)]) -> list[index.RunItem]:
    items = index.list_runs(db, id)
    if items is None:
        raise HTTPException(404, "Không tìm thấy dự án.")
    return items


@router.post("/projects", status_code=201, dependencies=[*_WRITE, Depends(has_room)])
def create_project(
    project: ProjectCreate,
    settings: _SETTINGS,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(get_current_user)],
) -> ProjectCreated:
    key = pipeline.create(pipeline.LocalStorage(settings.data_dir / "drawing"), project)
    index.record_project(db, key, project.name, project.road_class, user.id)
    return ProjectCreated(id=key, project=project, warning="Bộ luật có ngưỡng chưa xác minh.")


@router.put("/projects/{id}/settings", dependencies=_WRITE)
def update_settings(
    id: str, body: ProjectSettings, settings: _SETTINGS, db: Annotated[Session, Depends(get_db)]
) -> Project:
    """Sửa tốc độ, loại đường, cấp đường, mặt đường, địa hình. Cần chạy kiểm tra lại mới có kết quả mới."""
    project = pipeline.update_settings(_store(settings, id), id, body)
    index.set_road_class(db, id, project.road_class)
    return project


def _store(settings: Settings, key: str) -> pipeline.LocalStorage:
    store = pipeline.LocalStorage(settings.data_dir / "drawing")
    try:
        pipeline.project_for(store, key)
    except FileNotFoundError:
        raise HTTPException(404, "Không tìm thấy dự án.") from None
    return store


def _result(settings: Settings, key: str) -> pipeline.Result:
    store = _store(settings, key)
    try:
        return pipeline.result_for(store, key)
    except FileNotFoundError:
        raise HTTPException(409, "Chưa có kết quả xử lý bản vẽ.") from None


def record_upload(
    db: Session, store: pipeline.LocalStorage, key: str, revision: str, name: str, data: bytes, *, sketch: bool = False
) -> None:
    """Dự án tạo trước khi có chỉ mục được nhập lười: ghi dự án rồi ghi phiên bản."""
    if db.get(index.DrawingProject, key) is None:
        project = pipeline.project_for(store, key)
        index.record_project(db, key, project.name, getattr(project, "road_class", "cao_toc"), None)
        db.get(index.DrawingProject, key).imported = True
        db.commit()
    index.record_revision(db, key, revision, name, data, sketch=sketch)


def _upload_result(id: str, file: UploadFile, settings: Settings, formats: dict[str, str]) -> UploadResult:
    if file.size is not None and file.size > settings.max_upload_mb * 1024**2:
        raise HTTPException(413, f"Tệp vượt quá giới hạn {settings.max_upload_mb} MiB.")
    filename = file.filename or "tệp"
    if filename.lower().endswith(".dwg"):
        raise HTTPException(422, _DWG)
    warnings = [_SAMPLE_WARNING]
    file_format = formats.get(PurePath(filename).suffix.lower())
    if file_format is None:
        warnings.append("Không nhận diện được định dạng từ phần mở rộng của tệp.")
    return UploadResult(project_id=id, filename=filename, format=file_format or "unknown", warnings=warnings)


@router.post("/projects/{id}/dxf-plan", dependencies=_WRITE)
def read_dxf_plan_upload(id: str, file: _UPLOAD, settings: _SETTINGS) -> DxfPlan:
    """Liệt kê các nét liền trong DXF để người dùng chọn tim tuyến. Không lưu tệp."""
    info = _upload_result(id, file, settings, _DRAWING_FORMATS)
    store = _store(settings, id)
    if info.format != "dxf":
        raise HTTPException(422, "Tệp không phải DXF.")
    try:
        return read_dxf_plan(file.file.read(), pipeline.project_for(store, id))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/projects/{id}/ifc-plan", dependencies=_WRITE)
def read_ifc_plan_upload(id: str, file: _UPLOAD, settings: _SETTINGS) -> DxfPlan:
    """Liệt kê các tim tuyến trong IFC 4.3 để người dùng chọn khi có nhiều tuyến. Không lưu tệp."""
    info = _upload_result(id, file, settings, _DRAWING_FORMATS)
    store = _store(settings, id)
    if info.format != "ifc":
        raise HTTPException(422, "Tệp không phải IFC.")
    try:
        return read_ifc_plan(file.file.read(), pipeline.project_for(store, id))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/projects/{id}/landxml-plan", dependencies=_WRITE)
def read_landxml_plan_upload(id: str, file: _UPLOAD, settings: _SETTINGS) -> DxfPlan:
    """Liệt kê các tuyến trong LandXML để người dùng chọn khi có nhiều tuyến. Không lưu tệp."""
    info = _upload_result(id, file, settings, _DRAWING_FORMATS)
    store = _store(settings, id)
    if info.format != "landxml":
        raise HTTPException(422, "Tệp không phải LandXML.")
    try:
        return read_landxml_plan(file.file.read(), pipeline.project_for(store, id))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/projects/{id}/files", dependencies=_WRITE)
def upload_drawing(
    id: str,
    file: _UPLOAD,
    settings: _SETTINGS,
    db: Annotated[Session, Depends(get_db)],
    layer: Annotated[str | None, Query(max_length=255, description="Lớp DXF chứa tim tuyến")] = None,
    part: Annotated[int | None, Query(ge=1, description="Thứ tự nét theo dxf-plan, hoặc tuyến theo ifc-plan, landxml-plan")] = None,
    start: Annotated[list[float] | None, Query(description="Kinh, vĩ độ điểm đầu nét của DXF dùng tọa độ cục bộ")] = None,
    toward: Annotated[list[float] | None, Query(description="Kinh, vĩ độ điểm chỉ hướng về cuối nét")] = None,
    unit_m: Annotated[float, Query(description="Một đơn vị bản vẽ dài bao nhiêu mét, dùng cùng start và toward")] = 1,
    swap_axes: Annotated[bool, Query(description="Lật hình vì bản vẽ ghi X là hướng Bắc, dùng cùng start và toward")] = False,
) -> UploadResult:
    info = _upload_result(id, file, settings, _DRAWING_FORMATS)
    store = _store(settings, id)
    if info.format not in {"landxml", "dxf", "ifc"}:
        raise HTTPException(422, "Hiện chỉ hỗ trợ kiểm tra LandXML, DXF và IFC 4.3.")
    place = None
    if start is not None or toward is not None:
        if info.format != "dxf":
            raise HTTPException(422, "Chỉ đặt lên bản đồ được bản vẽ DXF.")
        try:
            place = DxfPlacement(start=start, toward=toward, unit_m=unit_m, swap_axes=swap_axes)
        except ValidationError:
            raise HTTPException(422, "Hai điểm đặt hoặc đơn vị bản vẽ không hợp lệ.") from None
    data = file.file.read()
    info.warnings = ["Bộ luật có ngưỡng chưa xác minh."]
    # LandXML không chọn tuyến thì để bước kiểm tra báo lỗi, như trước.
    if info.format != "landxml" or part is not None:
        project = pipeline.project_for(store, id)
        try:
            if info.format == "ifc":
                model = parse_ifc(data, project, part=part)
            elif info.format == "landxml":
                model = parse_landxml(data, project, part=part)
            else:
                model = parse_dxf(data, project, layer=layer or DEFAULT_LAYER, part=part, place=place)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        info.warnings.extend(model.source.warnings)
    name = PurePath(info.filename).name
    chosen = {"dxf": {"layer": layer, "part": part, "place": place}, "ifc": {"part": part}, "landxml": {"part": part}}.get(info.format, {})
    record_upload(db, store, id, pipeline.upload(store, id, name, data, **chosen), name, data)
    return info


@router.post("/projects/{id}/process", dependencies=_WRITE)
def process_project(
    id: str,
    settings: _SETTINGS,
    background: BackgroundTasks,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(get_current_user)],
    mode: RuleMode = "demo",
) -> ProcessResult:
    store = _store(settings, id)
    try:
        revision = pipeline.current(store, id)
    except FileNotFoundError:
        raise HTTPException(409, "Chưa tải lên bản vẽ.") from None
    # Dữ liệu văn bản minh họa của API cũ không có tài liệu XML để kiểm tra.
    info = pipeline.upload_info(store, id, revision)
    if not info.processable:
        return ProcessResult(
            project_id=id,
            status="completed",
            warning="Tệp minh họa không chứa XML. Không tạo được kết quả kiểm tra.",
        )
    job = enqueue(
        db,
        pipeline.JOB_KIND,
        {
            "root": str(store.root.resolve()),
            "project_id": id,
            "revision": revision,
            "dem_path": str(settings.drawing_dem_path.resolve()) if settings.drawing_dem_path else None,
            "mode": mode,
            "site_manifest": str(settings.drawing_site_manifest.resolve()) if settings.drawing_site_manifest else None,
            "province_boundaries": str(settings.drawing_province_boundaries.resolve())
            if settings.drawing_province_boundaries and settings.drawing_province_table
            else None,
            "province_table": str(settings.drawing_province_table.resolve())
            if settings.drawing_province_boundaries and settings.drawing_province_table
            else None,
        },
        user.id,
    )
    # Dữ liệu hình học không hợp lệ cần được sửa trước khi chạy lại.
    job.max_attempts = 1
    db.commit()
    run_id = index.record_run(
        db, id, revision, job, mode, str(settings.drawing_dem_path) if settings.drawing_dem_path else None
    )
    if run_id is not None:
        job.payload = {**job.payload, "run_id": run_id}
        db.commit()
    background.add_task(pipeline.run_pending, db.get_bind(), job.id)
    return ProcessResult(
        project_id=id,
        status="queued",
        job_id=job.id,
        warning=(
            "Chế độ đã duyệt: chỉ chạy luật đã xác minh. Luật còn lại ghi là thiếu dữ liệu."
            if mode == "verified"
            else "Bộ luật có ngưỡng chưa xác minh. Xem cảnh báo địa lý trong kết quả mô hình."
        ),
    )


@router.get("/projects/{id}/coverage", dependencies=_VIEW)
def get_coverage(id: str, settings: _SETTINGS) -> CoverageResult:
    """Trạng thái từng luật của lần chạy hiện tại: đạt, không đạt, không áp dụng, thiếu dữ liệu, lỗi."""
    result = _result(settings, id)
    return CoverageResult(mode=result.mode, conclusion=result.conclusion, outcomes=result.outcomes)


@router.get("/projects/{id}/model", dependencies=_VIEW)
def get_model(id: str, settings: _SETTINGS) -> ModelResult:
    if id != "mau":
        result = _result(settings, id)
        return ModelResult(
            model=result.model,
            centerline=result.centerline,
            km_posts=result.km_posts,
            advisories=[v for v in result.violations if v.severity == "info"],
        )
    model = RoadModel.model_validate(
        {
            "project": {
                "name": f"Tuyến minh họa ({id})",
                "crs": "EPSG:3405",
                "design_speed_kmh": 100,
                "road_class": "cao_toc",
                "terrain": "dong_bang",
            },
            "alignment": {
                "start_station": 0,
                "horizontal": [
                    {
                        "type": "line",
                        "sta_start": 0,
                        "length": 1000,
                        "start": [500000, 2300000],
                        "bearing_deg": 0,
                    }
                ],
                "vertical": [{"sta": 0, "elev": 12}, {"sta": 1000, "elev": 18}],
                "superelevation": [],
            },
            "typical_sections": [],
            "source": {"file": "tuyen_mau.xml", "format": "landxml", "warnings": [_SAMPLE_WARNING]},
        }
    )
    start = (105.0, 20.799)
    end = (105.0, 20.808)
    return ModelResult(
        model=model,
        centerline=LineString(type="LineString", coordinates=[start, end]),
        km_posts=[
            KmPost(station=0, label="Km 0+000", coordinates=start),
            KmPost(station=1000, label="Km 1+000", coordinates=end),
        ],
    )


@router.get(
    "/projects/{id}/corridor.glb",
    dependencies=_VIEW,
    response_class=Response,
    responses={
        200: {
            "description": "GLB theo trục Đông, Bắc, cao độ của dự án, đơn vị mét.",
            "content": {"model/gltf-binary": {"schema": {"type": "string", "format": "binary"}}},
            "headers": {
                "X-Placement-Matrix": {"schema": {"type": "string"}, "description": "Ma trận mẫu."},
                "X-Origin-Lon": {"schema": {"type": "number"}, "description": "Kinh độ WGS84."},
                "X-Origin-Lat": {"schema": {"type": "number"}, "description": "Vĩ độ WGS84."},
                "X-Origin-Height": {"schema": {"type": "number"}, "description": "Cao độ thiết kế (m)."},
                "X-Grid-Convergence": {"schema": {"type": "number"}, "description": "Phương vị thật của trục Bắc lưới chiếu (độ)."},
            },
        }
    },
)
def get_corridor(id: str, settings: _SETTINGS) -> Response:
    if id != "mau":
        store = _store(settings, id)
        try:
            data, (lon, lat, height) = pipeline.corridor_for(store, id)
        except FileNotFoundError:
            raise HTTPException(409, "Chưa có mô hình thân đường.") from None
        return Response(
            data,
            media_type="model/gltf-binary",
            headers={
                "X-Origin-Lon": str(lon),
                "X-Origin-Lat": str(lat),
                "X-Origin-Height": str(height),
                "X-Grid-Convergence": str(grid_convergence(pipeline.project_for(store, id).crs, (lon, lat))),
                "Access-Control-Expose-Headers": "X-Origin-Lon, X-Origin-Lat, X-Origin-Height, X-Grid-Convergence",
            },
        )
    scene = b'{"asset":{"version":"2.0"},"scene":0,"scenes":[{}]}'
    scene += b" " * (-len(scene) % 4)
    header = struct.pack("<4sII", b"glTF", 2, 20 + len(scene))
    chunk = struct.pack("<I4s", len(scene), b"JSON") + scene
    return Response(
        header + chunk,
        media_type="model/gltf-binary",
        headers={"X-Placement-Matrix": json.dumps(_GLB_TRANSFORM), "X-Drawing-Sample": "true"},
    )


@router.get("/projects/{id}/violations", dependencies=_VIEW)
def get_violations(id: str, settings: _SETTINGS, include_info: bool = False) -> list[Violation]:
    """Thêm cảnh báo mức info (G-CROSS, G-CUTFILL) khi include_info=true."""
    if id != "mau":
        return _result(settings, id).visible(include_info)
    return [
        Violation.model_validate(
            {
                "id": "V-MAU-001",
                "rule_id": "H-RMIN",
                "title": "Ví dụ sai phạm bán kính đường cong nằm",
                "severity": "high",
                "sta_from": 200,
                "sta_to": 400,
                "measured": {"value": 10, "unit": "m"},
                "required": {"op": ">=", "value": 20, "unit": "m"},
                "citation": {"doc": "Dữ liệu minh họa", "clause": "Chưa xác minh", "table": "Chưa xác minh"},
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[105.0, 20.8008, 13.2], [105.0, 20.8026, 14.4]],
                },
                "explanation": _SAMPLE_WARNING,
                "confidence": "needs_review",
            }
        )
    ]


@router.post("/projects/{id}/violations/{violation_id}/explain", dependencies=_VIEW)
def explain_violation(
    id: str,
    violation_id: str,
    settings: _SETTINGS,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(get_current_user)],
) -> ExplainOut:
    """AI diễn giải một phát hiện, chỉ khi người dùng bấm. Không đổi kết quả kiểm."""
    result = _result(settings, id)
    violation = next((v for v in result.violations if v.id == violation_id), None)
    if violation is None:
        raise HTTPException(404, "Không tìm thấy lỗi này trong kết quả hiện tại.")
    llm = provider_for(settings, user.id, db)
    if isinstance(llm, FakeLLM):
        raise HTTPException(409, "Hệ thống chưa nối AI.")
    try:
        return explain(llm, result.model, violation, model=settings.llm_model_judge)
    except LLMUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get(
    "/projects/{id}/report.xlsx",
    dependencies=_VIEW,
    response_class=Response,
    responses={200: {"content": {_XLSX_TYPE: {"schema": {"type": "string", "format": "binary"}}}}},
)
def get_report(id: str, settings: _SETTINGS, db: Annotated[Session, Depends(get_db)], include_info: bool = False) -> Response:
    if id != "mau":
        result = _result(settings, id)
        return Response(
            build_report_xlsx(
                result.visible(include_info),
                result.model,
                outcomes=result.outcomes,
                mode=result.mode,
                conclusion=result.conclusion,
                legal=project_legal(db, settings, id, date.today()),
                dossier=project_dossier(settings, id, date.today()),
            ),
            media_type=_XLSX_TYPE,
            headers={"Content-Disposition": 'attachment; filename="bao-cao.xlsx"'},
        )
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sai phạm minh họa"
    sheet.append(
        [
            "Mã luật",
            "Tiêu đề",
            "Từ lý trình (m)",
            "Đến lý trình (m)",
            "Giá trị đo",
            "Toán tử",
            "Giá trị yêu cầu",
            "Đơn vị",
            "Cảnh báo",
        ]
    )
    for violation in get_violations(id, settings):
        sheet.append(
            [
                violation.rule_id,
                violation.title,
                violation.sta_from,
                violation.sta_to,
                violation.measured.value,
                violation.required.op,
                violation.required.value,
                violation.required.unit,
                violation.explanation,
            ]
        )
    with BytesIO() as output:
        workbook.save(output)
        content = output.getvalue()
    return Response(
        content,
        media_type=_XLSX_TYPE,
        headers={
            "Content-Disposition": 'attachment; filename="bao-cao-mau.xlsx"',
            "X-Drawing-Sample": "true",
        },
    )


@router.post("/projects/{id}/layers", dependencies=_WRITE)
def upload_layer(id: str, file: _UPLOAD, settings: _SETTINGS) -> UploadResult:
    info = _upload_result(id, file, settings, _LAYER_FORMATS)
    if info.format == "geojson":
        store = _store(settings, id)
        data = file.file.read()
        try:
            row_polygon(data)
        except (GEOSException, ValueError):
            raise HTTPException(422, "Cần lớp ranh giới GeoJSON đa giác hợp lệ theo WGS84.") from None
        store.write(f"{id}/row.geojson", data)
        info.warnings = ["Chạy lại kiểm tra để áp dụng ranh giới mặt bằng mới."]
    return info


@router.post("/projects/{id}/sketch", dependencies=_WRITE)
def upload_sketch(
    id: str, sketch: Sketch, settings: _SETTINGS, db: Annotated[Session, Depends(get_db)]
) -> UploadResult:
    store = _store(settings, id)
    try:
        model = build_sketch(sketch, pipeline.project_for(store, id))
    except (ValueError, ProjError, OverflowError) as exc:
        raise HTTPException(422, "Không dựng được tuyến. " + str(exc)) from exc
    data = sketch.model_dump_json().encode()
    revision = pipeline.upload(store, id, model.source.file, data, sketch=True)
    record_upload(db, store, id, revision, model.source.file, data, sketch=True)
    return UploadResult(
        project_id=id, filename=model.source.file, format="sketch", warnings=model.source.warnings
    )


@router.get("/projects/{id}/plan.dxf", dependencies=_VIEW)
def download_plan(id: str, settings: _SETTINGS) -> Response:
    result = _result(settings, id)
    return Response(
        plan_dxf(result.model, result.visible(False)),
        media_type="application/dxf",
        headers={"Content-Disposition": 'attachment; filename="binh-do.dxf"'},
    )


@router.get("/samples/tuyen_mau.xml", dependencies=_VIEW, response_class=FileResponse)
def get_sample() -> FileResponse:
    """Bản vẽ mẫu có lỗi cài sẵn, để người dùng xem thử hệ thống."""
    return FileResponse(SAMPLE_DIR / "tuyen_mau.xml", media_type="application/xml")


@router.get("/references", dependencies=_VIEW)
def search_references(settings: _SETTINGS, q: str) -> list[dict]:
    """Tra cứu giới hạn trong bản trích theo trang từ kho PDF công khai."""
    query = " ".join(q.casefold().split())
    if not 3 <= len(query) <= 120:
        raise HTTPException(422, "Nhập từ 3 đến 120 ký tự.")
    matches = []
    root = settings.drawing_library_dir / "normalized"
    for path in sorted(root.glob("vanban-*/*.jsonl"), reverse=True):
        if not path.resolve().is_relative_to(root.resolve()):
            continue
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(record, dict) or not str(record.get("source")).startswith(
                    "https://datafiles.chinhphu.vn/cpp/files/vbpq/"
                ):
                    continue
                content = " ".join(str(record.get("text", "")).split())
                pos = content.casefold().find(query)
                if pos >= 0:
                    matches.append(
                        {
                            "source": record["source"],
                            "page": record.get("page"),
                            "excerpt": content[max(0, pos - 85) : pos + len(query) + 105],
                        }
                    )
                if len(matches) >= 20:
                    return matches
    return matches
