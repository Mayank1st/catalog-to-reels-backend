"""Alembic uses the app's own engine and models, so there is one database address and one description of the tables."""
from alembic import context

import app.models  # noqa: F401  fills Base.metadata
from app.db.base import Base
from app.db.session import get_engine

with get_engine(write=True).connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, render_as_batch=True)  # SQLite changes a table by copying it
    with context.begin_transaction():
        context.run_migrations()
