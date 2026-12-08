from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

type JobHandler = Callable[[Session, dict[str, Any]], dict[str, Any]]

_handlers: dict[str, JobHandler] = {}


def job_handler(kind: str) -> Callable[[JobHandler], JobHandler]:
    def register(handler: JobHandler) -> JobHandler:
        _handlers[kind] = handler
        return handler

    return register


def get_handler(kind: str) -> JobHandler:
    try:
        return _handlers[kind]
    except KeyError:
        raise LookupError(f"Chưa đăng ký hàm xử lý cho job {kind}") from None


@job_handler("noop")
def noop(_db: Session, _payload: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True}
