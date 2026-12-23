"""Connections to SQLite, and the write transaction every rule relies on."""
from contextlib import contextmanager
from functools import cache
from pathlib import Path
from typing import Iterator

from sqlalchemy import Engine, NullPool, create_engine, event
from sqlalchemy.orm import Session

from app.core.config import settings


@cache
def _engine(file: Path) -> Engine:
    """NullPool: every session opens its own short-lived connection, so threads never share one."""
    engine = create_engine(f"sqlite:///{file}", poolclass=NullPool, connect_args={"timeout": 30})

    @event.listens_for(engine, "connect")
    def on_connect(connection, _):
        connection.isolation_level = None  # Python's driver must not begin transactions by itself: it would do it late, and without the lock
        for pragma in ("journal_mode = WAL", "foreign_keys = ON", "synchronous = NORMAL"):
            connection.execute(f"PRAGMA {pragma}")

    @event.listens_for(engine, "begin")
    def on_begin(connection):
        connection.exec_driver_sql("BEGIN IMMEDIATE" if connection.get_execution_options().get("write") else "BEGIN")

    return engine


def engine(write: bool = False) -> Engine:
    return _engine(settings.data_dir / "app.db").execution_options(write=write)


@contextmanager
def read() -> Iterator[Session]:
    """For looking only. What it returns can still be read after the session has closed."""
    with Session(engine(), expire_on_commit=False) as db:
        yield db


@contextmanager
def write() -> Iterator[Session]:
    """BEGIN IMMEDIATE takes the write lock before the first query, so check-then-insert cannot race another thread.
    Commits at the end; any exception rolls everything back."""
    with Session(engine(write=True), expire_on_commit=False) as db, db.begin():
        yield db
