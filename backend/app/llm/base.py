"""Lớp trừu tượng LLM. Mọi nơi gọi LLM đi qua `LLMProvider` để thay được (Claude / local / Fake)."""

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.core.config import Settings


@dataclass
class LLMResult:
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


class LLMError(RuntimeError):
    pass


class LLMUnavailable(LLMError):
    """Không gọi được mô hình (chưa đăng nhập, hết hạn mức, lỗi mạng). Khác với mô hình trả lời sai định dạng."""


class LLMProvider(Protocol):
    def generate(self, system: str, user: str, *, model: str, max_tokens: int = 1024) -> LLMResult: ...


@dataclass
class FakeLLM:
    """Bản giả xác định cho test: `responder(system, user, model)` hoặc danh sách trả lời lần lượt."""

    responses: list[str] = field(default_factory=list)
    responder: Any = None
    calls: list[dict[str, str]] = field(default_factory=list)

    def generate(self, system: str, user: str, *, model: str, max_tokens: int = 1024) -> LLMResult:
        self.calls.append({"system": system, "user": user, "model": model})
        if self.responder is not None:
            text = self.responder(system, user, model)
        elif self.responses:
            text = self.responses.pop(0)
        else:
            raise LLMError("FakeLLM hết câu trả lời được lập trình sẵn")
        return LLMResult(text=text, model=model)


def extract_json(text: str) -> Any:
    """Lấy JSON từ câu trả lời (chịu được ```json ... ``` và văn bản thừa quanh)."""
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    candidate = fenced.group(1) if fenced else text
    start = min((i for i in (candidate.find("{"), candidate.find("[")) if i >= 0), default=-1)
    if start < 0:
        raise LLMError("Không tìm thấy JSON trong câu trả lời của LLM")
    try:
        value, _ = json.JSONDecoder().raw_decode(candidate[start:])
    except json.JSONDecodeError as exc:
        raise LLMError(f"JSON không hợp lệ: {exc}") from None
    return value


def has_model(settings: Settings) -> bool:
    """Chọn Claude nhưng chưa điền khoá thì coi như chưa nối mô hình, để các phần còn lại vẫn chạy."""
    return settings.llm_provider != "fake" and (
        settings.llm_provider != "claude" or bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")))


def get_provider(settings: Settings) -> LLMProvider:
    if not has_model(settings):
        return FakeLLM()
    if settings.llm_provider == "claude":
        from app.llm.claude import ClaudeProvider

        return ClaudeProvider()
    raise LLMError(f"llm_provider không hỗ trợ: {settings.llm_provider}")
