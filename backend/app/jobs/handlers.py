"""Import mọi module có đăng ký job handler để worker biết cách xử lý các loại job."""

from app.drawing import pipeline as _drawing  # noqa: F401
from app.eval import runner as _eval  # noqa: F401
from app.ingest import service as _ingest  # noqa: F401
from app.knowledge import passages as _knowledge  # noqa: F401
from app.retrieval import index as _retrieval  # noqa: F401
from app.review import pipeline as _review  # noqa: F401
