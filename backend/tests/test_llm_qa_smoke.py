import json
from types import SimpleNamespace

import pytest
from app.llm.base import FakeLLM, LLMError, extract_json, get_provider
from app.llm.claude import ClaudeProvider
from app.qa.answer import NO_BASIS, answer_question
from app.qa.verifier import Passage, norm, verify_quote

P1 = Passage(1, "5.2.3 Bề rộng làn xe\nBề rộng một làn xe  tối thiểu là 3,5 m đối với đường cấp III.", "Mục 5.2.3")
P2 = Passage(2, "Điều 8. Tốc độ thiết kế phải phù hợp với cấp đường.", "Điều 8")


def reply(answer: object, citations: list[dict]) -> str:
    return "Đây là kết quả:\n```json\n" + json.dumps({"answer": answer, "citations": citations}) + "\n```"


def test_verify_quote_normalization() -> None:
    assert verify_quote("bề rộng một làn xe tối thiểu là 3,5 m", P1)  # khoảng trắng kép + hoa/thường
    assert not verify_quote("Bề rộng làn xe tối thiểu là 3,75 m", P1)  # bịa số
    assert not verify_quote("ngắn", P1)  # quá ngắn
    assert not verify_quote("Bề rộng một làn xe tối thiểu", P2)  # sai chunk
    assert not verify_quote("Bề rộng một làn xe tối thiểu", None)
    assert norm("A  –  B") == "a - b"


def test_grounded_answer_and_fabricated_citation_rejected() -> None:
    llm = FakeLLM([reply("Làn xe rộng tối thiểu 3,5 m.", [
        {"chunk_id": 1, "quote": "Bề rộng một làn xe tối thiểu là 3,5 m"},
        {"chunk_id": 1, "quote": "Đường cấp III phải rộng 4,0 m theo TCVN 9999:2020"},
    ])])
    out = answer_question(llm, "Làn xe rộng bao nhiêu?", [P1, P2], model="claude-sonnet-5-5")
    assert out.grounded and len(out.citations) == 1 and len(out.rejected) == 1
    assert out.confidence == 0.5
    assert llm.calls[0]["model"] == "claude-sonnet-5-5" and "Làn xe rộng bao nhiêu" in llm.calls[0]["user"]


@pytest.mark.parametrize(
    "response",
    [
        reply(None, []),
        reply("Trả lời không nguồn", []),
        reply("Trả lời bịa", [{"chunk_id": 1, "quote": "Câu này hoàn toàn không có trong đoạn"}]),
        reply("Sai id", [{"chunk_id": 99, "quote": "Bề rộng một làn xe tối thiểu là 3,5 m"}]),
        "không phải json",
        '{"answer": "x", "citations": [{"oops": 1}]}',
    ],
)
def test_no_valid_citation_means_no_basis(response: str) -> None:
    out = answer_question(FakeLLM([response]), "Q?", [P1], model="m")
    assert out.answer == NO_BASIS and not out.grounded and out.citations == []


def test_no_passages_skips_llm() -> None:
    llm = FakeLLM()
    assert answer_question(llm, "Q?", [], model="m").answer == NO_BASIS and llm.calls == []


def test_extract_json_variants() -> None:
    assert extract_json('xin chào {"a": 1} hết') == {"a": 1}
    assert extract_json("```json\n[1, 2]\n```") == [1, 2]
    with pytest.raises(LLMError):
        extract_json("không có gì")
    with pytest.raises(LLMError):
        extract_json("{hỏng")


def test_provider_selection() -> None:
    assert isinstance(get_provider(SimpleNamespace(llm_provider="fake")), FakeLLM)  # type: ignore[arg-type]
    with pytest.raises(LLMError):
        get_provider(SimpleNamespace(llm_provider="nope"))  # type: ignore[arg-type]


def test_claude_provider_builds_cached_request_without_network() -> None:
    captured: dict = {}

    class FakeMessages:
        def create(self, **kwargs: object) -> object:
            captured.update(kwargs)
            usage = SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=7, cache_creation_input_tokens=0)
            return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text="ok")], usage=usage)

    provider = ClaudeProvider(client=SimpleNamespace(messages=FakeMessages()))  # type: ignore[arg-type]
    result = provider.generate("SYS", "USER", model="claude-haiku-5-5", max_tokens=50)
    assert result.text == "ok" and result.cache_read_tokens == 7 and result.output_tokens == 5
    assert captured["model"] == "claude-haiku-5-5" and captured["max_tokens"] >= 50
    assert captured["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert captured["messages"] == [{"role": "user", "content": "USER"}]
