"""The write lock every rule stands on, and the migrations."""
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
import sql
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from app.db.base import Base
from app.db.init import init_database
from app.db.session import get_engine, read, write
from app.models import Batch, Brand
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError


def test_a_write_holds_the_lock_from_its_first_look():
    """Eight threads look, wait and then insert if they saw nothing. Without BEGIN IMMEDIATE, they would all see nothing."""
    def add(_):
        with write() as db:
            if not db.scalar(select(func.count(Brand.id)).where(Brand.name == "x")):
                time.sleep(0.05)
                db.add(Brand(name="x"))

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(add, range(8)))
    assert sql.one("SELECT COUNT(*) FROM brands WHERE name = 'x'")[0] == 1


def test_a_failed_write_leaves_nothing():
    with pytest.raises(ZeroDivisionError), write() as db:
        db.add(Brand(name="x"))
        db.flush()
        1 / 0
    assert not sql.one("SELECT 1 FROM brands WHERE name = 'x'")


def test_looking_does_not_wait_for_a_write():
    with write() as db:
        db.add(Brand(name="x"))
        db.flush()
        with read() as other:
            assert not other.scalar(select(Brand).where(Brand.name == "x"))


def test_the_database_itself_refuses_a_second_running_batch():
    new = lambda key: Batch(brand_id=1, idem_key=key, mode="fake", state="planning", started_at="now")
    with write() as db:
        db.add(new("a"))
    with pytest.raises(IntegrityError), write() as db:
        db.add(new("b"))


def test_the_migrations_make_the_tables_that_the_models_describe():
    with get_engine().connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []


def test_a_database_from_before_alembic_is_kept():
    sql.run("DROP TABLE alembic_version")
    sql.run("UPDATE brands SET name = 'Mine' WHERE id = 1")
    init_database()
    assert sql.one("SELECT name FROM brands WHERE id = 1")[0] == "Mine"
    assert sql.one("SELECT version_num FROM alembic_version")[0] == "0001"
