"""AI giải thích lỗi: chỉ gửi số liệu cần thiết, loại câu trả lời bịa số hoặc kết luận thay kỹ sư."""

import json
from collections.abc import Iterator

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing import router as drawing_router
from app.drawing.explain import invented_numbers
from app.drawing.samples import DEFAULT_DIR
from app.llm.base import FakeLLM, LLMUnavailable
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user
from tests.test_drawing_legal import PROJECT, ROOT


class Model:
    """Mô hình thật giả lập: khác FakeLLM vì FakeLLM nghĩa là chưa nối AI."""

    def __init__(self, *answers: str | Exception) -> None:
        self.answers, self.seen = list(answers), []

    def generate(self, system: str, user: str, *, model: str, max_tokens: int = 1024):
        self.seen.append(user)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return FakeLLM([answer]).generate(system, user, model=model)


def _json(reason: str, *fixes: str) -> str:
    return json.dumps({"reason": reason, "fixes": list(fixes)}, ensure_ascii=False)


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "ky-su", "contributor")
    with TestClient(create_app(settings)) as test_client:
        test_client.headers.update(login_headers(test_client, "ky-su"))
        yield test_client


@pytest.fixture
def violation(client: TestClient) -> tuple[str, dict]:
    key = client.post(ROOT, json=PROJECT | {"name": "Tên bí mật"}).json()["id"]
    data = (DEFAULT_DIR / "tuyen_mau.xml").read_bytes()
    client.post(f"{ROOT}/{key}/files", files={"file": ("tuyen_mau.xml", data)}).raise_for_status()
    client.post(f"{ROOT}/{key}/process").raise_for_status()
    row = next(v for v in client.get(f"{ROOT}/{key}/violations").json() if v["rule_id"] == "H-RMIN")
    return f"{ROOT}/{key}/violations/{row['id']}/explain", row


def _use(monkeypatch: pytest.MonkeyPatch, model: object) -> None:
    monkeypatch.setattr(drawing_router, "provider_for", lambda *_: model)


def test_sends_only_the_finding_and_returns_the_answer(client, violation, monkeypatch) -> None:
    url, row = violation
    required = f"{row['required']['value']:g}"
    model = Model(_json("Đường cong quá gắt.", f"Tăng bán kính lên ít nhất {required} m."))
    _use(monkeypatch, model)
    body = client.post(url).json()
    assert body["fixes"] == [f"Tăng bán kính lên ít nhất {required} m."] and "có thể sai" in body["note"]
    sent = model.seen[0]
    assert required in sent and "Tên bí mật" not in sent and "tuyen_mau" not in sent
    assert all(str(int(x)) not in sent for point in row["geometry"]["coordinates"] for x in point[:2] if x > 10_000)


@pytest.mark.parametrize("bad", [
    _json("Bán kính phải từ 987 m.", "Tăng bán kính."), _json("Đường cong gắt.", "Sửa xong thì đạt chuẩn."), "không phải JSON", _json("Thiếu hướng sửa.")])
def test_bad_answer_is_retried_once_then_dropped(client, violation, monkeypatch, bad: str) -> None:
    url, _ = violation
    _use(monkeypatch, Model(bad, _json("Đường cong gắt.", "Tăng bán kính.")))
    assert client.post(url).status_code == 200
    model = Model(bad, bad, _json("Không được gọi tới.", "x"))
    _use(monkeypatch, model)
    response = client.post(url)
    assert response.status_code == 502 and len(model.seen) == 2 and "987" not in response.text


def test_missing_model_limit_and_unknown_finding(client, violation, monkeypatch) -> None:
    url, row = violation
    assert client.post(url).status_code == 409
    _use(monkeypatch, Model(LLMUnavailable("Hết hạn mức tháng này.")))
    response = client.post(url)
    assert response.status_code == 503 and response.json()["detail"] == "Hết hạn mức tháng này."
    assert client.post(url.replace(row["id"], "khong-co")).status_code == 404
    client.headers.pop("Authorization")
    assert client.post(url).status_code == 401


@pytest.mark.parametrize(("answer", "context", "expected"), [
    ("R 1.000 m", "R 1000 m", False), ("dài 1.234,5 m", "1234.5", False), ("dốc 4,50 %", "4.5", False), ("dài 1.234,5 m", "1234", True),
    ("Km 0+200", "Km 0+200", False), ("rộng 3,75 m", "3.5", True), ("không có số", "", False),
    ("Mục 2.5.3.1", "Mục 2.5.3.1 Bảng 1", False), ("Mục 2.5.3.2", "Mục 2.5.3.1", True), ("Mục 2.5.3.2", "", True)])
def test_number_check_reads_vietnamese_formats(answer: str, context: str, expected: bool) -> None:
    assert invented_numbers(answer, context) is expected
