import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.core.config import settings
from app.models import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

config.set_main_option("sqlalchemy.url", settings.SQLALCHEMY_DATABASE_URI)


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


# Revision IDs were renumbered to a sequential 0001..N scheme. Databases stamped with the
# original auto-generated IDs are transparently re-stamped so `alembic upgrade head` keeps
# working without a reset. (The old empty "002" duplicate maps onto 0002.)
_LEGACY_REVISIONS = {
    "24208e4a5d48": "0001",
    "69fa23f45c0f": "0002",
    "261c2cec3c72": "0002",
    "24c271ccd591": "0003",
    "29bef24bce15": "0004",
    "005_complete_specs": "0005",
}


def _remap_legacy_revisions(connection: Connection) -> None:
    from sqlalchemy import inspect, text

    try:
        if not inspect(connection).has_table("alembic_version"):
            return
        current = (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
        )
        for old in current:
            if old in _LEGACY_REVISIONS:
                connection.execute(
                    text("UPDATE alembic_version SET version_num = :new WHERE version_num = :old"),
                    {"new": _LEGACY_REVISIONS[old], "old": old},
                )
    finally:
        # Always end the autobegun transaction. If it stayed open, Alembic would treat the
        # migration run as an *external* transaction and never commit it.
        connection.commit()


def do_run_migrations(connection: Connection) -> None:
    _remap_legacy_revisions(connection)
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Run migrations in 'online' mode using asyncpg engine."""
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
