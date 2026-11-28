from collections.abc import Iterator

from sqlalchemy import event, inspect, text
from sqlmodel import Session, SQLModel, create_engine

from ..config import get_settings
from . import models  # noqa: F401  (register tables)

_engine = None


def get_engine():
    global _engine
    if _engine is None:
        _engine = create_engine(get_settings().db_url, connect_args={"check_same_thread": False, "timeout": 30})
        event.listen(_engine, "connect", _sqlite_pragmas)
        SQLModel.metadata.create_all(_engine)
        _migrate(_engine)
    return _engine


def _sqlite_pragmas(dbapi_conn, _record) -> None:
    # WAL lets readers and the single writer work concurrently; busy_timeout makes short
    # overlaps wait instead of failing with "database is locked".
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA busy_timeout=30000")
    cursor.close()


def _migrate(engine) -> None:
    """Add columns introduced after a table was created (create_all only creates missing tables)."""
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            existing = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing:
                    continue
                ddl = column.type.compile(engine.dialect)
                default = column.default.arg if column.default is not None and not callable(column.default.arg) else None
                clause = f" DEFAULT {default!r}" if isinstance(default, (str, int, float)) else ""
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {ddl}{clause}'))


def get_session() -> Iterator[Session]:
    with Session(get_engine()) as session:
        yield session
