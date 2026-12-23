"""LLM judge cho điều khoản định tính: BẮT BUỘC trích dẫn nguyên văn đã được verifier xác nhận."""

from dataclasses import dataclass

from app.llm.base import LLMError, LLMProvider, extract_json
from app.qa.verifier import Citation, Passage, verify_citations

SYSTEM = """Bạn kiểm tra một câu trong hồ sơ thiết kế có phù hợp với CÁC ĐOẠN TIÊU CHUẨN được cung cấp hay không.
Chỉ dựa vào các đoạn này. Nếu không đủ căn cứ, verdict là "unclear".
Trả về DUY NHẤT JSON: {"verdict": "consistent"|"inconsistent"|"unclear", "explanation": "<tiếng Việt, ngắn>",
"citations": [{"chunk_id": <số>, "quote": "<SAO CHÉP NGUYÊN VĂN từ đoạn>"}]}. verdict khác "unclear" bắt buộc có trích dẫn."""


@dataclass(frozen=True)
class Judgement:
    verdict: str
    explanation: str
    citations: list[Citation]
    rejected: list[Citation]
    failed: bool = False  # mô hình lỗi, khác với "không đủ căn cứ"


def judge(llm: LLMProvider, statement: str, passages: list[Passage], *, model: str) -> Judgement:
    if not passages:
        return Judgement("unclear", "Không tìm thấy điều khoản liên quan trong kho.", [], [])
    body = "\n\n".join(f"[chunk_id={p.chunk_id}] {p.label}\n{p.text}" for p in passages)
    try:
        data = extract_json(llm.generate(SYSTEM, f"ĐOẠN TIÊU CHUẨN:\n{body}\n\nCÂU TRONG HỒ SƠ: {statement}", model=model,
                                         max_tokens=800).text)
        verdict = str(data.get("verdict", "unclear"))
        raw = [Citation(int(c["chunk_id"]), str(c["quote"])) for c in data.get("citations", [])]
        explanation = str(data.get("explanation", ""))
    except (LLMError, KeyError, TypeError, ValueError, AttributeError):
        return Judgement("unclear", "Không phân tích được phản hồi của mô hình.", [], [], failed=True)
    valid, rejected = verify_citations(raw, passages)
    if verdict not in ("consistent", "inconsistent") or not valid:
        return Judgement("unclear", explanation or "Không đủ căn cứ.", valid, rejected)
    return Judgement(verdict, explanation, valid, rejected)
