"""API chọn gói AI cá nhân làm mô hình chính. Chỉ có tác dụng khi hệ thống chạy trên máy cá nhân."""

from time import monotonic
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.deps import require_role
from app.auth.models import User
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.documents.service import audit
from app.llm import personal
from app.llm.base import LLMError

router = APIRouter(prefix="/ai", tags=["ai"])
Admin = Annotated[User, Depends(require_role("admin"))]
Cfg = Annotated[Settings, Depends(get_settings)]
OFF = "Chỉ dùng được gói AI cá nhân khi hệ thống chạy trên máy của bạn (bash bat-drawing.sh)."


class ChoiceIn(BaseModel):
    provider: Literal["none", "claude", "chatgpt"]
    model: str = Field("", max_length=64)


@router.get("/personal")
def personal_ai(user: Admin, settings: Cfg) -> dict:
    if not settings.personal_ai:
        return {"enabled": False, "message": OFF, "active": None, "providers": []}
    choice = personal.load_choice(settings)
    providers = []
    for tool in personal.TOOLS.values():
        state = personal.status(tool.id)
        providers.append({"id": tool.id, "name": tool.name, "installed": state.installed, "ready": state.ready, "detail": state.detail,
                          "login_command": tool.login, "install_url": tool.install,
                          "models": personal.models(tool.id) if state.ready else []})
    return {"enabled": True, "message": None, "providers": providers,
            "active": {"provider": choice.provider, "model": choice.model, "mine": choice.user_id == user.id} if choice else None}


@router.put("/personal")
def choose(data: ChoiceIn, user: Admin, settings: Cfg, db: Annotated[Session, Depends(get_db)]) -> dict:
    if not settings.personal_ai:
        raise HTTPException(409, OFF)
    choice = None
    if data.provider != "none":
        if data.model and not personal.MODEL_NAME.fullmatch(data.model):
            raise HTTPException(422, "Tên model không hợp lệ")
        state = personal.status(data.provider)
        if not state.ready:
            raise HTTPException(409, f"{personal.TOOLS[data.provider].name}: {state.detail}")
        choice = personal.Choice(data.provider, data.model, user.id)
    personal.save_choice(settings, choice)
    audit(db, user.id, "ai.choose", "user", user.id, provider=data.provider, model=data.model)
    db.commit()
    return {"provider": data.provider, "model": data.model}


@router.post("/personal/test")
def test(user: Admin, settings: Cfg) -> dict:
    """Gọi thử một câu ngắn; có dùng một phần nhỏ hạn mức của gói."""
    choice = personal.load_choice(settings)
    if choice is None or choice.user_id != user.id:
        raise HTTPException(409, "Bạn chưa chọn gói AI nào.")
    started = monotonic()
    try:
        result = personal.PersonalProvider(choice).generate("Trả lời bằng tiếng Việt, đúng một câu ngắn.", "Hãy chào người dùng.", model="")
    except LLMError as exc:
        raise HTTPException(502, str(exc)) from None
    return {"text": result.text[:300], "model": result.model, "seconds": round(monotonic() - started, 1)}
