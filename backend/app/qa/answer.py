"""Hỏi đáp có trích dẫn bắt buộc. Không có trích dẫn hợp lệ ⇒ "không đủ căn cứ"."""

from dataclasses import dataclass, field

from app.llm.base import LLMError, LLMProvider, LLMUnavailable, extract_json
from app.qa.verifier import Citation, Passage, verify_citations

NO_BASIS = "Không đủ căn cứ trong kho văn bản để trả lời câu hỏi này."

SYSTEM_PROMPT = """Bạn là trợ lý tra cứu tiêu chuẩn kỹ thuật và văn bản pháp luật ngành giao thông xây dựng Việt Nam.
Chỉ được dùng các ĐOẠN NGUỒN được cung cấp. Không dùng kiến thức bên ngoài, không suy đoán số hiệu hay con số.
Mỗi nhận định phải kèm trích dẫn: chunk_id và quote là câu trích SAO CHÉP NGUYÊN VĂN từ đoạn nguồn đó.
Nếu các đoạn nguồn không đủ để trả lời, trả lời đúng JSON: {"answer": null, "citations": []}.
Trả về DUY NHẤT một JSON: {"answer": "<trả lời tiếng Việt>", "citations": [{"chunk_id": <số>, "quote": "<nguyên văn>"}]}."""


@dataclass
class Answer:
    answer: str | None
    citations: list[Citation] = field(default_factory=list)
    rejected: list[Citation] = field(default_factory=list)
    confidence: float = 0.0
    grounded: bool = False
    model: str | None = None


def _render(passages: list[Passage]) -> str:
    return "\n\n".join(f"[chunk_id={p.chunk_id}] {p.label}\n{p.text}" for p in passages)


def answer_question(llm: LLMProvider, question: str, passages: list[Passage], *, model: str) -> Answer:
    if not passages:
        return Answer(NO_BASIS)
    user = f"ĐOẠN NGUỒN:\n{_render(passages)}\n\nCÂU HỎI: {question}"
    try:
        result = llm.generate(SYSTEM_PROMPT, user, model=model, max_tokens=1500)
        data = extract_json(result.text)
        raw = [Citation(int(c["chunk_id"]), str(c["quote"])) for c in data.get("citations", [])]
        text = data.get("answer")
    except LLMUnavailable:
        raise  # lỗi kết nối không phải là "không đủ căn cứ"
    except (LLMError, KeyError, TypeError, ValueError, AttributeError):
        return Answer(NO_BASIS)
    valid, rejected = verify_citations(raw, passages)
    if not text or not valid:
        return Answer(NO_BASIS, rejected=rejected)
    confidence = len(valid) / (len(valid) + len(rejected))
    return Answer(str(text), valid, rejected, confidence, grounded=True, model=result.model)
