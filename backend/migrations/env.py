"""Alembic reads the same settings and metadata as the application."""

from alembic import context
from app.core.config import get_settings
from app.database.base import Base
from app.database.session import get_engine

import app.models  # noqa: F401 — register all canonical tables

target_metadata = Base.metadata

if context.is_offline_mode():
    context.configure(
        url=get_settings().database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()
else:

    def run(connection):
        context.configure(
            connection=connection, target_metadata=target_metadata, compare_type=True
        )
        with context.begin_transaction():
            context.run_migrations()

    supplied_connection = context.config.attributes.get("connection")
    if supplied_connection is not None:
        run(supplied_connection)
    else:
        with get_engine().connect() as connection:
            run(connection)
