"""Alembic environment.

The URL comes from the app's settings (no secrets in alembic.ini). ``target_metadata``
is the ORM metadata so future ``--autogenerate`` diffs work, with ``include_schemas``
on so the ``internship`` schema is compared. The ``alembic_version`` bookkeeping table
is intentionally kept in the default (``public``) schema so a downgrade can drop the
whole ``internship`` schema without destroying Alembic's own state.
"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from internship_engine.config import get_settings
from internship_engine.warehouse.models import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

settings = get_settings()
# configparser treats '%' as interpolation; URL-encoded passwords need it escaped.
config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        include_schemas=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_schemas=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
