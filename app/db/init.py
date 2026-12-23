"""Bring the database up to date. Called at every start, so a fresh checkout needs no extra step."""
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from app.core.config import ROOT, settings
from app.db import seed
from app.db.session import engine

FIRST = "0001"


def init() -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    alembic = Config(ROOT / "alembic.ini")
    tables = inspect(engine()).get_table_names()
    if "brands" in tables and "alembic_version" not in tables:
        command.stamp(alembic, FIRST)  # made before this app used Alembic; its tables are those of the first migration
    command.upgrade(alembic, "head")
    seed.demo_users()
