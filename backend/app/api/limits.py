import re

from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings, get_settings

MEBIBYTE = 1024 * 1024
MAX_STANDARD_BODY_BYTES = 64 * 1024
UPLOAD_BODY_OVERHEAD_BYTES = MEBIBYTE
_STANDARD_BODY_PREFIXES = ("/auth/", "/admin/", "/qa/")
_UPLOAD_PATHS = {"/corpus/upload", "/validity/import", "/reviews", "/knowledge/sources", "/knowledge/documents"}
_DRAWING_UPLOAD_PATH = re.compile(r"/drawing/projects/[^/]+/(?:files|layers)")
_EVALUATE_PATH = re.compile(r"/index/[^/]+/evaluate")


class RequestBodyLimitMiddleware:
    def __init__(self, app: ASGIApp, settings: Settings | None = None) -> None:
        self.app = app
        self.settings = settings

    def _body_limit(self, scope: Scope) -> int | None:
        path = scope["path"]
        root_path = scope.get("root_path", "").rstrip("/")
        if root_path and path.startswith(root_path + "/"):
            path = path[len(root_path):]
        endpoint = path.removesuffix("/")
        if re.fullmatch(r"/drawing/projects/[^/]+/sketch", endpoint):
            return MAX_STANDARD_BODY_BYTES
        if path.startswith(_STANDARD_BODY_PREFIXES) or endpoint in {"/feedback", "/drawing/projects"}:
            return MAX_STANDARD_BODY_BYTES
        if (
            endpoint in _UPLOAD_PATHS
            or _EVALUATE_PATH.fullmatch(endpoint)
            or _DRAWING_UPLOAD_PATH.fullmatch(endpoint)
        ):
            settings = self.settings if self.settings is not None else get_settings()
            return settings.max_upload_mb * MEBIBYTE + UPLOAD_BODY_OVERHEAD_BYTES
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        limit = self._body_limit(scope) if scope["type"] == "http" else None
        if limit is None:
            await self.app(scope, receive, send)
            return

        received = 0
        reading_body = True

        async def limited_receive() -> Message:
            nonlocal received, reading_body
            message = await receive()
            reading_body = message["type"] == "http.request" and message.get("more_body", False)
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    reading_body = False
                    raise HTTPException(413, "Nội dung yêu cầu quá lớn")
            return message

        rejected = False

        async def limited_send(message: Message) -> None:
            nonlocal rejected
            if message["type"] == "http.response.start":
                # Một số endpoint có thể bỏ qua body, ví dụ khi thiếu Content-Type.
                try:
                    while reading_body:
                        await limited_receive()
                except HTTPException as exc:
                    rejected = True
                    response = JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
                    await response(scope, receive, send)
            if not rejected:
                await send(message)

        await self.app(scope, limited_receive, limited_send)
