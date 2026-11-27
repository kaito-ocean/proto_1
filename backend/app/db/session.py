"""Database engine and per-request sessions."""

from collections.abc import Iterator

import logging

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import Base

log = logging.getLogger(__name__)
_engine: Engine | None = None
SessionLocal = sessionmaker(autoflush=False, expire_on_commit=False)


def _sqlite_pragmas(dbapi_conn, _):
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA foreign_keys=ON")  # SQLite ignores foreign keys unless asked
    cur.execute("PRAGMA journal_mode=WAL")  # safer concurrent reads/writes, crash-resilient
    cur.close()


def init_db(url: str) -> Engine:
    global _engine
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    _engine = create_engine(url, connect_args=connect_args)
    if url.startswith("sqlite"):
        event.listen(_engine, "connect", _sqlite_pragmas)
    # create_all only creates missing tables. Once the schema stabilises we switch to Alembic migrations.
    Base.metadata.create_all(_engine)
    add_missing_columns(_engine)
    SessionLocal.configure(bind=_engine)
    return _engine


def add_missing_columns(engine: Engine) -> list[str]:
    """Minimal forward-only migration: add new *nullable* columns to existing tables.

    create_all() creates missing tables but never changes existing ones, so a database made by
    an older version would lack new columns. This adds them (no data is changed or removed).
    Anything more complex (renames, type changes) will need proper Alembic migrations.
    """
    added = []
    insp = inspect(engine)
    for table in Base.metadata.sorted_tables:
        if not insp.has_table(table.name):
            continue
        existing = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name in existing:
                continue
            if not col.nullable:
                raise RuntimeError(f"Can't auto-add required column {table.name}.{col.name}; needs a migration")
            ddl = col.type.compile(dialect=engine.dialect)
            with engine.begin() as conn:
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {ddl}'))
            added.append(f"{table.name}.{col.name}")
            log.info("Added column %s.%s", table.name, col.name)
    return added


def dispose_db() -> None:
    global _engine
    if _engine is not None:
        _engine.dispose()
        _engine = None


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
