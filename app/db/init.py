"""Bring the database up to date. Called at every start, so a fresh checkout needs no extra step."""
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from app.core.config import ROOT, settings
from app.db.seed import create_demo_users
from app.db.session import get_engine

FIRST_MIGRATION = "0001"


def init_database() -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    alembic_config = Config(ROOT / "alembic.ini")

    # A database made before this app used Alembic has the tables of the first migration already
    tables = inspect(get_engine()).get_table_names()
    if "brands" in tables and "alembic_version" not in tables:
        command.stamp(alembic_config, FIRST_MIGRATION)

    command.upgrade(alembic_config, "head")
    create_demo_users()
