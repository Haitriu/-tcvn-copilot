"""Lưu `InfraModel` theo dự án trong kho tệp của Drawing.

Mỗi lần tải lên là một phiên bản riêng `<dự án>/infra/<phiên bản>/`. Bản thiết kế không bao giờ bị
sửa. Phép đặt lên bản đồ được tính lại từ bản thiết kế và ghi riêng, nên đặt lại nhiều lần không cộng dồn.
"""

from uuid import uuid4

from app.drawing.pipeline import Storage
from app.infra.models import InfraModel

DESIGN = "design.json"
PLACED = "placed.json"
PLACEMENT = "placement.json"


def save_design(store: Storage, key: str, infra: InfraModel) -> str:
    revision = uuid4().hex
    store.write(f"{key}/infra/{revision}/{DESIGN}", infra.model_dump_json().encode())
    store.write(f"{key}/infra/current", revision.encode())
    return revision


def current(store: Storage, key: str) -> str:
    return store.read(f"{key}/infra/current").decode()


def load(store: Storage, key: str, *, placed: bool = False) -> InfraModel:
    """Bản đã đặt nếu `placed` và đã có, ngược lại bản thiết kế. Thiếu bản thiết kế thì FileNotFoundError."""
    revision = current(store, key)
    if placed:
        try:
            return InfraModel.model_validate_json(store.read(f"{key}/infra/{revision}/{PLACED}"))
        except FileNotFoundError:
            pass
    return InfraModel.model_validate_json(store.read(f"{key}/infra/{revision}/{DESIGN}"))


def has_placement(store: Storage, key: str) -> bool:
    try:
        store.read(f"{key}/infra/{current(store, key)}/{PLACED}")
    except FileNotFoundError:
        return False
    return True


def save_placement(store: Storage, key: str, placement_json: bytes, placed: InfraModel) -> None:
    revision = current(store, key)
    store.write(f"{key}/infra/{revision}/{PLACEMENT}", placement_json)
    store.write(f"{key}/infra/{revision}/{PLACED}", placed.model_dump_json().encode())
