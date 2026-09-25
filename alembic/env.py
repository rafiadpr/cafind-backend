"""
Alembic Migration Environment
================================
Configured for SQLAlchemy 2.x async with asyncpg.
"""

import asyncio
import os
from logging.config import fileConfig

# 1. LOAD DOTENV FIRST!
from dotenv import load_dotenv
load_dotenv()

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

# 2. NOW import settings so Pydantic sees the newly loaded .env file
from app.config import settings
from app.db.database import Base
import app.db.models  # noqa: F401 — registers Cafe, Review, AspectSentiment

# ── Alembic Config object ─────────────────────────────────────────────────────

config = context.config

# Inject DATABASE_URL from our settings (overrides alembic.ini sqlalchemy.url)
config.set_main_option("sqlalchemy.url", settings.DATABASE_URL)

# Set up logging from alembic.ini
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# The metadata object that autogenerate inspects
target_metadata = Base.metadata


# ── Migration helpers ─────────────────────────────────────────────────────────

def do_run_migrations(connection):
    """Synchronous migration runner — called inside async context."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        # Compare server defaults so Alembic detects default changes
        compare_server_default=True,
        # Include schemas (useful if you add schemas later)
        include_schemas=False,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations():
    """Create an async engine and run migrations inside run_sync."""
    url = config.get_main_option("sqlalchemy.url")
    connectable = create_async_engine(url, echo=False)
    
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_offline() -> None:
    """
    Run migrations in 'offline' mode — generates SQL without a live DB connection.
    Useful for reviewing migration SQL before applying it.

    Usage: alembic upgrade head --sql
    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode — requires a live DB connection."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
