"""Connections to SQLite, and the write transaction every rule relies on.

    with read() as db:    for looking only
    with write() as db:   takes the write lock first, commits at the end
"""
from contextlib import contextmanager
from functools import cache
from pathlib import Path
from typing import Iterator

from sqlalchemy import Engine, NullPool, create_engine, event
from sqlalchemy.orm import Session

from app.core.config import settings


def _set_up_connection(connection, _record) -> None:
    # Python's driver must not begin transactions by itself: it would do it late, and without the lock
    connection.isolation_level = None
    connection.execute("PRAGMA journal_mode = WAL")  # reading works while another thread writes
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA synchronous = NORMAL")


def _begin_transaction(connection) -> None:
    is_write = connection.get_execution_options().get("write")
    if is_write:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
    else:
        connection.exec_driver_sql("BEGIN")


@cache
def _create_engine(file: Path) -> Engine:
    """NullPool: every session opens its own short connection, so threads never share one."""
    engine = create_engine(
        f"sqlite:///{file}",
        poolclass=NullPool,
        connect_args={"timeout": 30},  # wait up to 30 s for another thread's write to end
    )
    event.listen(engine, "connect", _set_up_connection)
    event.listen(engine, "begin", _begin_transaction)
    return engine


def get_engine(write: bool = False) -> Engine:
    engine = _create_engine(settings.data_dir / "app.db")
    return engine.execution_options(write=write)


@contextmanager
def read() -> Iterator[Session]:
    """For looking only. What it returns can still be used after the session has closed."""
    with Session(get_engine(), expire_on_commit=False) as db:
        yield db


@contextmanager
def write() -> Iterator[Session]:
    """BEGIN IMMEDIATE takes the write lock before the first query. So when code checks something and
    then saves, no other thread can change it in between. Any exception undoes everything."""
    with Session(get_engine(write=True), expire_on_commit=False) as db:
        with db.begin():
            yield db
