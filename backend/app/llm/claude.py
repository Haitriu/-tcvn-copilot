"""Provider Claude qua SDK `anthropic`. Phần system được đánh dấu cache (prompt caching)."""

import anthropic

from app.llm.base import LLMResult, LLMUnavailable


class ClaudeProvider:
    def __init__(self, client: anthropic.Anthropic | None = None) -> None:
        # Khoá lấy từ biến môi trường ANTHROPIC_API_KEY.
        self._client = client or anthropic.Anthropic(max_retries=3, timeout=120.0)

    def generate(self, system: str, user: str, *, model: str, max_tokens: int = 1024) -> LLMResult:
        try:
            message = self._client.messages.create(
                model=model,
                max_tokens=max_tokens,
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user}],
            )
        except anthropic.APIError as exc:
            raise LLMUnavailable(f"Lỗi gọi Claude: {exc.__class__.__name__}") from None
        text = "".join(block.text for block in message.content if getattr(block, "type", "") == "text")
        usage = message.usage
        return LLMResult(
            text=text,
            model=model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_input_tokens or 0,
        )
