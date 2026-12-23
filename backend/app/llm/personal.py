"""Dùng gói AI cá nhân (Claude, ChatGPT) qua phần mềm gốc của hãng đã đăng nhập sẵn trên máy này.

Hệ thống chỉ chạy `claude` và `codex` như người dùng tự gõ lệnh. Việc đăng nhập do phần mềm của hãng làm;
ở đây không đọc, không lưu và không chuyển tiếp mã đăng nhập. Chỉ dùng được khi chạy trên máy cá nhân
(`PERSONAL_AI=1`), và chỉ cho tài khoản đã bật: gói cá nhân không được dùng chung cho nhiều người.
"""

import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.llm.base import FakeLLM, LLMProvider, LLMResult, LLMUnavailable, get_provider
from app.llm.usage import MeteredProvider

TIMEOUT_S = 180
STATUS_TIMEOUT_S = 20
MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._\[\]-]{0,63}")
_LIMIT = re.compile(r"(usage|rate|session|weekly|5-hour|opus|sonnet)[ -]limit|hit your .*limit|limit reached|too many requests", re.IGNORECASE)
_LOGIN = re.compile(r"not logged in|please run /login|codex login|invalid api key|authentication|oauth token|\b401\b", re.IGNORECASE)
_OLD = re.compile(r"unknown option|unexpected argument|unknown feature", re.IGNORECASE)


@dataclass(frozen=True)
class Tool:
    id: str
    name: str
    command: str
    login: str
    install: str
    hidden_env: tuple[str, ...]  # bỏ khoá API để lượt gọi dùng gói tháng, không âm thầm tính tiền theo lượng


TOOLS = {
    "claude": Tool("claude", "Claude (gói cá nhân)", "claude", "claude auth login", "https://code.claude.com/docs/en/setup",
                   ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",
                    "CLAUDE_CODE_USE_FOUNDRY")),
    "chatgpt": Tool("chatgpt", "ChatGPT (gói cá nhân)", "codex", "codex login", "https://github.com/openai/codex",
                    ("OPENAI_API_KEY", "CODEX_API_KEY")),
}
CLAUDE_MODELS = [{"id": "opus", "name": "Opus"}, {"id": "sonnet", "name": "Sonnet"}, {"id": "haiku", "name": "Haiku"}]
# Tắt mọi công cụ: hồ sơ tải lên có thể chứa câu lệnh cài sẵn, mô hình chỉ được đọc và viết chữ.
CODEX_OFF = ("shell_tool", "unified_exec", "apps", "plugins", "hooks")


@dataclass(frozen=True)
class Choice:
    provider: str
    model: str
    user_id: int


@dataclass(frozen=True)
class Status:
    installed: bool
    ready: bool
    detail: str


def _run(tool: Tool, args: list[str], *, stdin: str = "", cwd: str | None = None, timeout: float | None = None) -> tuple[int, str, str]:
    timeout = timeout or TIMEOUT_S
    path = shutil.which(tool.command)
    if path is None:
        raise LLMUnavailable(f"Chưa cài {tool.command} trên máy này.")
    env = {k: v for k, v in os.environ.items() if k not in tool.hidden_env}
    # Nhóm tiến trình riêng: hết giờ thì dừng được cả tiến trình con mà lệnh này mở ra.
    process = subprocess.Popen([path, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, encoding="utf-8", errors="replace", cwd=cwd, env=env, start_new_session=True)
    try:
        out, err = process.communicate(stdin, timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise LLMUnavailable(f"{tool.name} không trả lời trong {timeout:.0f} giây.") from None
    return process.returncode, out, err


def _explain(tool: Tool, message: str) -> str:
    detail = " ".join(line for line in message.splitlines() if line.strip() and not line.startswith("WARNING"))[-300:].strip()
    if _LIMIT.search(message):
        reason = f"{tool.name} đã hết hạn mức. Chờ hạn mức mở lại rồi thử tiếp."
    elif _LOGIN.search(message):
        reason = f"{tool.name} chưa đăng nhập hoặc phiên đã hết. Chạy lệnh: {tool.login}"
    elif _OLD.search(message):
        reason = f"Phiên bản {tool.command} trên máy không khớp. Hãy cập nhật {tool.command}."
    else:
        reason = f"{tool.name} báo lỗi."
    return f"{reason} ({detail})" if detail else reason


class PersonalProvider:
    """Tham số `model` của nơi gọi là tên model API nên bị bỏ qua; dùng model người dùng đã chọn cho gói của họ."""

    def __init__(self, choice: Choice) -> None:
        self.tool = TOOLS[choice.provider]
        self.model = choice.model
        self._failed: LLMUnavailable | None = None

    def generate(self, system: str, user: str, *, model: str, max_tokens: int = 1024) -> LLMResult:
        # Một lần rà soát gọi nhiều lượt: hết hạn mức ở lượt đầu thì không gọi thêm vô ích.
        if self._failed is not None:
            raise self._failed
        try:
            with tempfile.TemporaryDirectory(prefix="tcvn-ai-") as folder:
                return (self._claude if self.tool.id == "claude" else self._codex)(system, user, folder)
        except LLMUnavailable as exc:
            self._failed = exc
            raise

    def _claude(self, system: str, user: str, folder: str) -> LLMResult:
        args = ["-p", "--output-format", "json", "--tools", "", "--strict-mcp-config", "--safe-mode", "--restricted",
                "--no-session-persistence", "--system-prompt", system]
        if self.model:
            args += ["--model", self.model]
        code, out, err = _run(self.tool, args, stdin=user, cwd=folder)
        try:
            data = json.loads(out)
        except ValueError:
            data = None
        if not isinstance(data, dict) or "result" not in data:
            raise LLMUnavailable(_explain(self.tool, err or out))
        if code != 0 or data.get("is_error"):
            raise LLMUnavailable(_explain(self.tool, str(data["result"])))
        usage = data.get("usage") or {}
        return LLMResult(str(data["result"]), ", ".join(data.get("modelUsage") or {}) or self.model or "mặc định",
                         int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0),
                         int(usage.get("cache_read_input_tokens") or 0))

    def _codex(self, system: str, user: str, folder: str) -> LLMResult:
        answer = Path(folder) / "tra-loi.txt"
        work = Path(folder) / "trong"
        work.mkdir()
        args = ["exec", "--sandbox", "read-only", "--skip-git-repo-check", "--ephemeral", "--ignore-user-config", "--ignore-rules",
                "--color", "never", "--web-search", "disabled", "--no-subagents", "-C", str(work), "-o", str(answer)]
        for feature in CODEX_OFF:
            args += ["--disable", feature]
        if self.model:
            args += ["--model", self.model]
        code, out, err = _run(self.tool, [*args, "-"], stdin=f"{system}\n\n{user}", cwd=str(work))
        text = answer.read_text(encoding="utf-8").strip() if answer.exists() else ""
        if code != 0 or not text:
            raise LLMUnavailable(_explain(self.tool, err or out))
        return LLMResult(text, self.model or "mặc định của Codex")


def status(provider: str) -> Status:
    """Hỏi phần mềm của hãng xem đã đăng nhập bằng gói tháng chưa. Không trả email hay đường dẫn ra ngoài."""
    tool = TOOLS[provider]
    if shutil.which(tool.command) is None:
        return Status(False, False, f"Chưa cài {tool.command}.")
    try:
        if provider == "claude":
            code, out, _ = _run(tool, ["auth", "status", "--json"], timeout=STATUS_TIMEOUT_S)
            data = json.loads(out)
            if code != 0 or not data.get("loggedIn"):
                return Status(True, False, "Chưa đăng nhập.")
            if data.get("subscriptionType") or data.get("authMethod") in ("claude.ai", "oauth_token"):
                plan = str(data.get("subscriptionType") or "").capitalize()
                return Status(True, True, f"Đã đăng nhập, gói {plan}." if plan else "Đã đăng nhập.")
            return Status(True, False, "Đang đăng nhập bằng API key, không phải gói tháng.")
        code, out, err = _run(tool, ["login", "status"], timeout=STATUS_TIMEOUT_S)
        text = out + err
        if "using ChatGPT" in text:
            return Status(True, True, "Đã đăng nhập bằng tài khoản ChatGPT.")
        if code == 0 and "API key" in text:
            return Status(True, False, "Đang đăng nhập bằng API key, không phải gói tháng.")
        return Status(True, False, "Chưa đăng nhập.")
    except (LLMUnavailable, ValueError, AttributeError):
        return Status(True, False, f"Không đọc được trạng thái đăng nhập. Hãy cập nhật {tool.command}.")


def models(provider: str) -> list[dict[str, str]]:
    if provider == "claude":
        return CLAUDE_MODELS
    try:
        _, out, _ = _run(TOOLS[provider], ["debug", "models"], timeout=STATUS_TIMEOUT_S)
        return [{"id": m["slug"], "name": m.get("display_name") or m["slug"]} for m in json.loads(out)["models"]
                if m.get("visibility") == "list" and MODEL_NAME.fullmatch(m["slug"])]
    except (LLMUnavailable, ValueError, KeyError, TypeError):
        return []  # vẫn dùng được model mặc định của Codex


def _path(settings: Settings) -> Path:
    return settings.data_dir / "ai-ca-nhan.json"


def load_choice(settings: Settings) -> Choice | None:
    if not settings.personal_ai:
        return None
    try:
        data: Mapping = json.loads(_path(settings).read_text(encoding="utf-8"))
        choice = Choice(str(data["provider"]), str(data["model"]), int(data["user_id"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    valid = choice.provider in TOOLS and (not choice.model or MODEL_NAME.fullmatch(choice.model))
    return choice if valid else None


def save_choice(settings: Settings, choice: Choice | None) -> None:
    path = _path(settings)
    if choice is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(asdict(choice)), encoding="utf-8")
    temporary.replace(path)


def provider_for(settings: Settings, user_id: int | None, db: Session) -> LLMProvider:
    """Gói cá nhân nếu chính người này đã bật, còn lại theo cấu hình chung của máy chủ."""
    choice = load_choice(settings)
    if choice is not None and choice.user_id == user_id:
        return PersonalProvider(choice)
    provider = get_provider(settings)
    if settings.open_signup and not isinstance(provider, FakeLLM):
        return MeteredProvider(provider, settings, db, user_id)
    return provider
