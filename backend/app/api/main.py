from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session, sessionmaker

from app.api.limits import RequestBodyLimitMiddleware
from app.api.routes import router as api_router
from app.auth.access import Owner, own_project
from app.auth.admin import router as admin_router
from app.auth.deps import require_role
from app.auth.models import User
from app.auth.router import router as auth_router
from app.auth.signup import router as signup_router
from app.core.config import Settings, get_settings
from app.core.db import engine, get_db, init_db, make_engine
from app.drawing.legal_router import router as legal_router
from app.drawing.pdf_router import router as pdf_plan_router
from app.drawing.report_html import router as report_html_router
from app.drawing.router import router as drawing_router
from app.drawing.supplement_router import router as supplement_router
from app.drawing.variants_router import router as variants_router
from app.infra.router import router as placement_router
from app.jobs.models import Job
from app.knowledge.router import router as knowledge_router
from app.llm.router import router as ai_router
from app.traffic.router import router as traffic_router

jobs_router = APIRouter(prefix="/jobs", tags=["jobs"])


class JobStatus(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    status: str
    attempts: int
    max_attempts: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


@jobs_router.get("/{id}")
def get_job(
    id: int,
    db: Annotated[Session, Depends(get_db)],
    _user: Annotated[User, Depends(require_role("viewer"))],
    owner: Owner,
) -> JobStatus:
    job = db.get(Job, id)
    if job is None or (owner is not None and job.created_by != owner):
        raise HTTPException(status_code=404, detail="Không tìm thấy job")
    return JobStatus.model_validate(job)


def create_app(settings: Settings | None = None) -> FastAPI:
    app_engine = engine if settings is None else make_engine(settings.database_url)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            init_db(app_engine)
            yield
        finally:
            if settings is not None:
                app_engine.dispose()

    application = FastAPI(title="TCVN Copilot", lifespan=lifespan)
    application.add_middleware(RequestBodyLimitMiddleware, settings=settings)
    if settings is not None:
        sessions = sessionmaker(bind=app_engine, expire_on_commit=False)

        def get_app_db() -> Iterator[Session]:
            with sessions() as session:
                yield session

        application.dependency_overrides[get_db] = get_app_db
        application.dependency_overrides[get_settings] = lambda: settings

    @application.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        detail = [{key: error[key] for key in ("loc", "msg", "type")} for error in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": detail})

    @application.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    application.include_router(auth_router)
    application.include_router(signup_router)
    application.include_router(admin_router)
    application.include_router(jobs_router)
    application.include_router(api_router)
    for project_router in (drawing_router, variants_router, legal_router, report_html_router, placement_router, pdf_plan_router, supplement_router):
        application.include_router(project_router, dependencies=[Depends(own_project)])
    application.include_router(traffic_router)
    application.include_router(knowledge_router)
    application.include_router(ai_router)
    return application


app = create_app()
