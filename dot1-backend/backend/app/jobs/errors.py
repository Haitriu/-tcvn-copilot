"""Lưu loại ngoại lệ riêng với traceback trong trường error, kể cả khi phải cắt bớt."""

import builtins
import traceback

_PREFIX = "exception_class="
_MAX_LENGTH = 4000


def format_job_error(exc: Exception) -> str:
    header = f"{_PREFIX}{type(exc).__name__}\n"
    trace = "".join(traceback.format_exception(exc, limit=-8))
    return header + trace[-(_MAX_LENGTH - len(header)):]


def visible_job_error(error: str | None, *, admin: bool) -> str:
    if not error:
        return ""
    header, _, trace = error.partition("\n")
    if header.startswith(_PREFIX):
        name = header.removeprefix(_PREFIX)
        if name.isidentifier():
            return trace[-300:] if admin else name

    if admin:
        return error[-300:]
    # Job cũ chỉ lưu traceback. Chỉ nhận diện tên ngoại lệ chuẩn để tránh lộ nội dung.
    last_line = error.rstrip().split("\n")[-1]
    name = last_line.partition(":")[0]
    cls = getattr(builtins, name, None)
    return name if isinstance(cls, type) and issubclass(cls, BaseException) else "Exception"
