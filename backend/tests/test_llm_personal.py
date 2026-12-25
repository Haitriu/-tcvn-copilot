"""Gói AI cá nhân: chạy lệnh giả thay cho `claude` và `codex`, không gọi mạng."""

import json
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from time import monotonic

import pytest
from app.api.main import create_app
from app.core.config import Settings, get_settings
from app.llm import personal
from app.llm.base import FakeLLM, LLMUnavailable
from app.llm.personal import Choice, PersonalProvider, load_choice, provider_for, save_choice, status
from app.qa import service as qa_service
from app.retrieval.embed import FakeEmbedder
from app.retrieval.index import build_index, promote_index
from app.review.models import Finding
from app.review.pipeline import ReviewConfig, review
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from .conftest import login_headers, make_user
from .test_review_smoke import RULES, make_seed

LOGGED_IN = {"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "max", "email": "nguoi@vidu.vn"}


@pytest.fixture
def bin_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "bin"
    folder.mkdir()
    monkeypatch.setenv("PATH", str(folder))
    monkeypatch.setattr(personal, "TIMEOUT_S", 20)
    return folder


def install(folder: Path, name: str, body: str) -> Path:
    """Lệnh giả ghi lại tham số, môi trường, đầu vào của từng lượt gọi rồi chạy `body`."""
    log = folder / f"{name}.jsonl"
    script = folder / name
    script.write_text(f"""#!{sys.executable}
import json, os, sys, time
args = sys.argv[1:]
stdin = "" if args[:1] in (["auth"], ["login"], ["debug"]) else sys.stdin.read()
with open({str(log)!r}, "a") as f:
    f.write(json.dumps({{"args": args, "stdin": stdin, "env": sorted(os.environ), "cwd": os.listdir()}}) + "\\n")
{body}
""", encoding="utf-8")
    script.chmod(0o755)
    return log


def calls(log: Path) -> list[dict]:
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def claude_reply(result: str, *, error: bool = False) -> str:
    data = {"type": "result", "is_error": error, "result": result, "usage": {"input_tokens": 7, "output_tokens": 3},
            "modelUsage": {} if error else {"claude-opus-5-6": {}}}
    return f"print({json.dumps(data)!r}); sys.exit({int(error)})"


def test_claude_uses_the_plan_without_tools_or_api_key(bin_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in personal.TOOLS["claude"].hidden_env:
        monkeypatch.setenv(name, "1")
    log = install(bin_dir, "claude", claude_reply("xin chào"))
    out = PersonalProvider(Choice("claude", "opus", 1)).generate("HỆ THỐNG", "--CÂU HỎI", model="claude-haiku-5-5")
    assert (out.text, out.model, out.input_tokens, out.output_tokens) == ("xin chào", "claude-opus-5-6", 7, 3)
    call = calls(log)[0]
    args = call["args"]
    assert call["stdin"] == "--CÂU HỎI" and call["cwd"] == []
    assert args[args.index("--tools") + 1] == "" and args[args.index("--system-prompt") + 1] == "HỆ THỐNG"
    assert args[args.index("--model") + 1] == "opus"
    assert {"-p", "--strict-mcp-config", "--safe-mode", "--restricted", "--no-session-persistence"} <= set(args)
    assert not set(personal.TOOLS["claude"].hidden_env) & set(call["env"])


def test_codex_uses_the_plan_without_tools_or_api_key(bin_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "1")
    monkeypatch.setenv("CODEX_API_KEY", "1")
    log = install(bin_dir, "codex", 'open(args[args.index("-o") + 1], "w").write("trả lời\\n"); print("nhật ký")')
    out = PersonalProvider(Choice("chatgpt", "", 1)).generate("HỆ THỐNG", "CÂU HỎI", model="claude-haiku-5-5")
    assert out.text == "trả lời"
    call = calls(log)[0]
    args = call["args"]
    assert call["stdin"] == "HỆ THỐNG\n\nCÂU HỎI" and call["cwd"] == [] and "--model" not in args
    assert args[args.index("--sandbox") + 1] == "read-only" and args[args.index("--web-search") + 1] == "disabled"
    assert {args[i + 1] for i, a in enumerate(args) if a == "--disable"} == set(personal.CODEX_OFF)
    assert not {"OPENAI_API_KEY", "CODEX_API_KEY"} & set(call["env"])


@pytest.mark.parametrize(("provider", "body", "expected"), [
    ("claude", claude_reply("You've hit your limit · resets 3pm", error=True), "đã hết hạn mức"),
    ("claude", claude_reply("Not logged in · Please run /login", error=True), "claude auth login"),
    ("claude", 'sys.stderr.write("error: unknown option --restricted"); sys.exit(1)', "cập nhật claude"),
    ("chatgpt", 'sys.stderr.write("Error: Not logged in. Run `codex login`"); sys.exit(1)', "Chạy lệnh: codex login"),
    ("chatgpt", 'sys.stderr.write("You\'ve hit your usage limit."); sys.exit(1)', "đã hết hạn mức"),
    ("chatgpt", "pass", "báo lỗi"),
])
def test_failures_are_explained_and_not_retried(bin_dir: Path, provider: str, body: str, expected: str) -> None:
    log = install(bin_dir, personal.TOOLS[provider].command, body)
    llm = PersonalProvider(Choice(provider, "", 1))
    for _ in range(3):
        with pytest.raises(LLMUnavailable, match=expected):
            llm.generate("s", "u", model="")
    assert len(calls(log)) == 1


def test_timeout_stops_child_processes_too(bin_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(personal, "TIMEOUT_S", 1.5)
    pid = tmp_path / "pid"
    install(bin_dir, "claude", f"""import subprocess
child = subprocess.Popen([{sys.executable!r}, "-c", "import time; time.sleep(20)"])
open({str(pid)!r}, "w").write(str(child.pid)); child.wait()""")
    started = monotonic()
    with pytest.raises(LLMUnavailable, match="không trả lời"):
        PersonalProvider(Choice("claude", "", 1)).generate("s", "u", model="")
    assert monotonic() - started < 15  # tiến trình con còn sống sẽ giữ đầu ra và làm lượt gọi treo thêm
    try:  # tiến trình có thể biến mất ngay giữa lúc đọc, nên không hỏi exists() trước
        state = Path(f"/proc/{pid.read_text()}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        state = "gone"
    assert state in ("gone", "Z")


def test_missing_command(bin_dir: Path) -> None:
    assert not status("claude").installed and not status("chatgpt").installed
    with pytest.raises(LLMUnavailable, match="Chưa cài codex"):
        PersonalProvider(Choice("chatgpt", "", 1)).generate("s", "u", model="")


@pytest.mark.parametrize(("command", "body", "ready", "detail"), [
    ("claude", f"print({json.dumps(LOGGED_IN)!r})", True, "Đã đăng nhập, gói Max."),
    ("claude", """print('{"loggedIn": false}'); sys.exit(1)""", False, "Chưa đăng nhập."),
    ("claude", """print('{"loggedIn": true, "authMethod": "api_key"}')""", False, "Đang đăng nhập bằng API key, không phải gói tháng."),
    ("claude", "print('?')", False, "Không đọc được trạng thái đăng nhập. Hãy cập nhật claude."),
    ("codex", "sys.stderr.write('Logged in using ChatGPT')", True, "Đã đăng nhập bằng tài khoản ChatGPT."),
    ("codex", "print('Logged in using an API key - sk-***')", False, "Đang đăng nhập bằng API key, không phải gói tháng."),
    ("codex", "print('Not logged in'); sys.exit(1)", False, "Chưa đăng nhập."),
])
def test_status(bin_dir: Path, command: str, body: str, ready: bool, detail: str) -> None:
    install(bin_dir, command, body)
    state = status("claude" if command == "claude" else "chatgpt")
    assert (state.installed, state.ready, state.detail) == (True, ready, detail)


def test_codex_model_list(bin_dir: Path) -> None:
    catalog = {"models": [{"slug": "gpt-a", "display_name": "GPT A", "visibility": "list"}, {"slug": "an", "visibility": "hide"},
                          {"slug": "--xau", "visibility": "list"}]}
    install(bin_dir, "codex", f"print({json.dumps(catalog)!r})")
    assert personal.models("chatgpt") == [{"id": "gpt-a", "name": "GPT A"}]
    install(bin_dir, "codex", "print('hỏng')")
    assert personal.models("chatgpt") == []


def test_choice_is_only_for_its_owner_and_only_on_a_personal_machine(tmp_path: Path, db: Session) -> None:
    local = Settings(_env_file=None, data_dir=tmp_path, llm_provider="fake", personal_ai=True)
    assert load_choice(local) is None
    save_choice(local, Choice("claude", "opus", 7))
    assert isinstance(provider_for(local, 7, db), PersonalProvider)
    assert isinstance(provider_for(local, 8, db), FakeLLM) and isinstance(provider_for(local, None, db), FakeLLM)
    server = Settings(_env_file=None, data_dir=tmp_path, llm_provider="fake", personal_ai=False)
    assert isinstance(provider_for(server, 7, db), FakeLLM)
    (tmp_path / "ai-ca-nhan.json").write_text('{"provider": "claude", "model": "--dangerously-skip-permissions", "user_id": 7}')
    assert load_choice(local) is None
    save_choice(local, None)
    assert not (tmp_path / "ai-ca-nhan.json").exists()
    with pytest.raises(ValidationError, match="PERSONAL_AI"):
        Settings(_env_file=None, env="prod", jwt_secret="x" * 40, personal_ai=True)
    assert os.environ.get("PERSONAL_AI") is None


@pytest.fixture
def client(bin_dir: Path, settings: Settings, db: Session, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("PERSONAL_AI", "1")
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    get_settings.cache_clear()
    make_user(db, "chu", "admin")
    make_user(db, "admin2", "admin")
    make_user(db, "xem", "viewer")
    with TestClient(create_app(get_settings())) as c:
        yield c


CLAUDE = f"""if args[0] == "auth": print({json.dumps(LOGGED_IN)!r})
else: {claude_reply("Xin chào bạn.")}"""


def test_choose_test_and_stop_through_the_api(client: TestClient, bin_dir: Path, tmp_path: Path) -> None:
    owner, other, viewer = (login_headers(client, name) for name in ("chu", "admin2", "xem"))
    assert client.get("/ai/personal", headers=viewer).status_code == 403
    assert client.put("/ai/personal", headers=viewer, json={"provider": "claude"}).status_code == 403
    assert client.post("/ai/personal/test", headers=owner).status_code == 409
    missing = client.put("/ai/personal", headers=owner, json={"provider": "claude"})
    assert missing.status_code == 409 and "Chưa cài claude" in missing.json()["detail"]

    log = install(bin_dir, "claude", CLAUDE)
    assert client.put("/ai/personal", headers=owner, json={"provider": "claude", "model": "--x"}).status_code == 422
    assert client.put("/ai/personal", headers=owner, json={"provider": "claude", "model": "opus"}).status_code == 200
    state = client.get("/ai/personal", headers=owner)
    assert state.json()["active"] == {"provider": "claude", "model": "opus", "mine": True}
    assert "nguoi@vidu.vn" not in state.text and str(tmp_path) not in state.text
    assert client.get("/ai/personal", headers=other).json()["active"]["mine"] is False
    tried = client.post("/ai/personal/test", headers=owner).json()
    assert (tried["text"], tried["model"]) == ("Xin chào bạn.", "claude-opus-5-6")
    assert client.post("/ai/personal/test", headers=other).status_code == 409
    assert sum(c["args"][0] == "-p" for c in calls(log)) == 1

    assert client.put("/ai/personal", headers=owner, json={"provider": "none"}).status_code == 200
    assert client.get("/ai/personal", headers=owner).json()["active"] is None


def test_server_mode_refuses_personal_plans(settings: Settings, db: Session, bin_dir: Path) -> None:
    make_user(db, "chu", "admin")
    log = install(bin_dir, "claude", CLAUDE)
    assert not settings.personal_ai  # mặc định là tắt
    with TestClient(create_app(settings)) as server:
        owner = login_headers(server, "chu")
        assert server.get("/ai/personal", headers=owner).json()["enabled"] is False
        assert server.put("/ai/personal", headers=owner, json={"provider": "claude"}).status_code == 409
    assert calls(log) == []


def seed_index(db: Session, root: Path) -> None:
    make_seed(db)
    promote_index(db, build_index(db, FakeEmbedder(), root=root / "index").id)


def test_ask_uses_the_plan_only_for_its_owner(db: Session, settings: Settings, bin_dir: Path, tmp_path: Path) -> None:
    seed_index(db, tmp_path)
    local = settings.model_copy(update={"personal_ai": True, "llm_provider": "fake"})
    save_choice(local, Choice("claude", "", 7))
    question = "Bề rộng một làn xe tối thiểu là bao nhiêu?"
    log = install(bin_dir, "claude", """import re
chunk = int(re.search(r"chunk_id=(\\d+)", stdin).group(1))
text = stdin.split("]", 1)[1].split("\\n", 1)[1][:60].split("\\n")[0]
print(json.dumps({"result": json.dumps({"answer": "Trả lời từ gói.", "citations": [{"chunk_id": chunk, "quote": text}]}), "modelUsage": {"claude-x": {}}}))""")
    answer, sources = qa_service.ask(db, local, question, user_id=7)
    assert answer.grounded and answer.answer == "Trả lời từ gói." and answer.model == "claude-x" and sources
    other, _ = qa_service.ask(db, local, question, user_id=8)
    assert not other.grounded and other.answer in (qa_service.NO_MODEL, qa_service.OFF_TOPIC) and len(calls(log)) == 1

    install(bin_dir, "claude", claude_reply("You've hit your limit", error=True))
    limited, sources = qa_service.ask(db, local, question, user_id=7)
    assert "đã hết hạn mức" in limited.answer and not limited.grounded and sources


def test_review_says_what_was_not_checked_when_the_plan_runs_out(db: Session, bin_dir: Path) -> None:
    source_id, retriever = make_seed(db)
    log = install(bin_dir, "claude", claude_reply("You've hit your limit", error=True))
    run = review(db, source_id, PersonalProvider(Choice("claude", "", 1)), ReviewConfig(RULES), retriever=retriever)
    messages = [f.message for f in db.scalars(select(Finding).where(Finding.run_id == run.id)) if f.category == "coverage"]
    assert len(messages) == 2 and "Không trích xuất được" in messages[0] and "Không phán định được" in messages[1]
    assert len(calls(log)) == 1
