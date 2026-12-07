"""Import mọi module có đăng ký job handler để worker biết cách xử lý các loại job."""

from app.ingest import service as _ingest  # noqa: F401
