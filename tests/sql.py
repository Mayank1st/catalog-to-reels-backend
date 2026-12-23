"""Looks into the database the way any other program would, so the tests do not trust the app's own queries."""
import sqlite3
from contextlib import closing

from app.core.config import settings


def _connect() -> sqlite3.Connection:
    con = sqlite3.connect(settings.database_url.removeprefix("sqlite:///"), timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    return con


def one(query: str, *args) -> sqlite3.Row | None:
    with closing(_connect()) as con:
        return con.execute(query, args).fetchone()


def rows(query: str, *args) -> list[sqlite3.Row]:
    with closing(_connect()) as con:
        return con.execute(query, args).fetchall()


def run(query: str, *args) -> None:
    with closing(_connect()) as con:
        con.execute(query, args)
