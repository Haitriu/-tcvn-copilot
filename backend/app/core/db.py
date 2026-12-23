from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from sqlite3 import Connection as SQLiteConnection

from sqlalchemy import Connection, Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry, StaticPool

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    return datetime.now(UTC)


def _enable_foreign_keys(connection: SQLiteConnection, _record: ConnectionPoolEntry) -> None:
    connection.execute("PRAGMA foreign_keys=ON").close()


def _begin_before_savepoint(connection: Connection, _name: str | None) -> None:
    # sqlite3 ở chế độ mặc định không tự mở giao dịch trước SAVEPOINT.
    if not connection.connection.dbapi_connection.in_transaction:
        connection.exec_driver_sql("BEGIN")


def make_engine(url: str) -> Engine:
    database_url = make_url(url)
    if database_url.get_backend_name() == "sqlite":
        options = {"poolclass": StaticPool} if database_url.database in (None, "", ":memory:") else {}
        engine = create_engine(database_url, connect_args={"check_same_thread": False}, **options)
        event.listen(engine, "connect", _enable_foreign_keys)
        event.listen(engine, "savepoint", _begin_before_savepoint)
        return engine
    return create_engine(database_url)


engine = make_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


def init_db(engine: Engine) -> None:
    from app.auth import models as auth_models  # noqa: F401
    from app.documents import models as document_models  # noqa: F401
    from app.drawing import index as drawing_index  # noqa: F401
    from app.eval import models as eval_models  # noqa: F401
    from app.feedback import models as feedback_models  # noqa: F401
    from app.ingest import models as ingest_models  # noqa: F401
    from app.jobs import models as job_models  # noqa: F401
    from app.knowledge import models as knowledge_models  # noqa: F401
    from app.llm import usage as llm_usage  # noqa: F401
    from app.retrieval import models as retrieval_models  # noqa: F401
    from app.review import models as review_models  # noqa: F401
    from app.validity import models as validity_models  # noqa: F401

    filename = engine.url.database
    if (
        engine.dialect.name == "sqlite"
        and filename not in (None, "", ":memory:")
        and not engine.url.query.get("uri")
    ):
        Path(filename).parent.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(engine)
