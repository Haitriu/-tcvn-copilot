"""Lưu `InfraModel` theo dự án trong kho tệp của Drawing.

Mỗi lần tải lên là một phiên bản riêng `<dự án>/infra/<phiên bản>/`. Bản thiết kế không bao giờ bị
sửa. Phép đặt lên bản đồ được tính lại từ bản thiết kế và ghi riêng, nên đặt lại nhiều lần không cộng dồn.
"""

from hashlib import sha256
from uuid import uuid4

from app.drawing.models import with_settings
from app.drawing.pipeline import LocalStorage, Storage, project_for
from app.infra.declare import BridgeRecord
from app.infra.models import InfraModel
from app.infra.sight import SightRecord
from app.infra.site_check import ClearanceRecord

DESIGN = "design.json"
PLACED = "placed.json"
PLACEMENT = "placement.json"
DECLARED = "declared.json"
CLEARANCE = "clearance.json"
SIGHT = "sight.json"  # của dự án, vì tuyến chưa có cầu vẫn đo được


def save_design(
    store: Storage, key: str, infra: InfraModel, *,
    record: BridgeRecord | None = None, placement: tuple[bytes, InfraModel] | None = None,
) -> str:
    """Ghi đủ mọi tệp của bản mới rồi mới đổi bản hiện hành, để hai người lưu cùng lúc không trộn vào nhau."""
    revision = uuid4().hex
    store.write(f"{key}/infra/{revision}/{DESIGN}", infra.model_dump_json().encode())
    if record is not None:
        store.write(f"{key}/infra/{revision}/{DECLARED}", record.model_dump_json().encode())
    if placement is not None:
        save_placement(store, key, revision, *placement)
    store.write(f"{key}/infra/current", revision.encode())
    return revision


def current(store: Storage, key: str) -> str:
    return store.read(f"{key}/infra/current").decode()


def load(store: Storage, key: str, *, placed: bool = False, revision: str | None = None) -> InfraModel:
    """Bản đã đặt nếu `placed` và đã có, ngược lại bản thiết kế. Thiếu bản thiết kế thì FileNotFoundError.

    Cầu khai bằng biểu mẫu nằm trên tuyến của dự án nên theo tốc độ, loại đường hiện hành. Mô hình tải lên giữ khai báo riêng.
    """
    revision = revision or current(store, key)
    try:
        raw = store.read(f"{key}/infra/{revision}/{PLACED if placed else DESIGN}")
    except FileNotFoundError:
        if not placed:
            raise
        raw = store.read(f"{key}/infra/{revision}/{DESIGN}")
    infra = InfraModel.model_validate_json(raw)
    if not _exists(store, f"{key}/infra/{revision}/{DECLARED}"):
        return infra
    return infra.model_copy(update={"project": with_settings(infra.project, project_for(store, key))})


def _exists(store: Storage, path: str) -> bool:
    try:
        store.read(path)
    except FileNotFoundError:
        return False
    return True


def has_placement(store: Storage, key: str) -> bool:
    try:
        store.read(f"{key}/infra/{current(store, key)}/{PLACED}")
    except FileNotFoundError:
        return False
    return True


def save_placement(store: Storage, key: str, revision: str, placement_json: bytes, placed: InfraModel) -> None:
    store.write(f"{key}/infra/{revision}/{PLACEMENT}", placement_json)
    store.write(f"{key}/infra/{revision}/{PLACED}", placed.model_dump_json().encode())


def declaration(store: Storage, key: str) -> BridgeRecord | None:
    """None khi chưa có mô hình hoặc mô hình hiện hành là tệp JSON tải lên."""
    try:
        return BridgeRecord.model_validate_json(store.read(f"{key}/infra/{current(store, key)}/{DECLARED}"))
    except FileNotFoundError:
        return None


def declarations(store: LocalStorage, key: str) -> list[tuple[str, bool, BridgeRecord]]:
    """Mọi lần lưu bằng biểu mẫu, mới nhất trước: mã phiên bản, có phải bản hiện hành, bản khai báo."""
    folder = store.root / key / "infra"
    now = current(store, key) if (folder / "current").exists() else ""
    found = [(path.parent.name, path.parent.name == now, BridgeRecord.model_validate_json(path.read_bytes()))
             for path in folder.glob(f"*/{DECLARED}")]
    return sorted(found, key=lambda item: item[2].declared_at, reverse=True)


def load_placed(store: Storage, key: str) -> tuple[str, str, InfraModel]:
    """Phiên bản hiện hành, mã băm và nội dung bản đã đặt, đọc cùng một lần để không lẫn hai lần đặt."""
    revision = current(store, key)
    raw = store.read(f"{key}/infra/{revision}/{PLACED}")
    return revision, sha256(raw).hexdigest(), InfraModel.model_validate_json(raw)


def save_sight(store: Storage, key: str, record: SightRecord) -> None:
    store.write(f"{key}/{SIGHT}", record.model_dump_json().encode())


def last_sight(store: Storage, key: str) -> SightRecord | None:
    try:
        return SightRecord.model_validate_json(store.read(f"{key}/{SIGHT}"))
    except FileNotFoundError:
        return None


def save_clearance(store: Storage, key: str, revision: str, record: ClearanceRecord) -> None:
    store.write(f"{key}/infra/{revision}/{CLEARANCE}", record.model_dump_json().encode())


def last_clearance(store: Storage, key: str) -> tuple[ClearanceRecord, bool] | None:
    """Lần kiểm gần nhất của bản cầu hiện hành và việc nó còn khớp vị trí đặt hiện tại hay không."""
    try:
        revision = current(store, key)
        record = ClearanceRecord.model_validate_json(store.read(f"{key}/infra/{revision}/{CLEARANCE}"))
        placed = store.read(f"{key}/infra/{revision}/{PLACED}")
    except FileNotFoundError:
        return None
    return record, record.placed_sha256 == sha256(placed).hexdigest()
