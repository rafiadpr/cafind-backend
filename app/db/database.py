"""
Cafind Backend — Async Database Engine & Session Factory
=========================================================
Uses SQLAlchemy 2.x async API with asyncpg driver.

Usage in FastAPI routes (via Depends):
    async def route(db: AsyncSession = Depends(get_db)):
        result = await db.execute(select(Cafe))

Usage in services (direct):
    async with async_session() as session:
        ...
"""

from collections.abc import AsyncGenerator
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.config import settings


# ── Engine ────────────────────────────────────────────────────────────────────

engine = create_async_engine(
    settings.DATABASE_URL,
    # Pool configuration tuned for FastAPI's async workload.
    # pool_size=5 is safe for a small-to-medium team deployment.
    pool_size=5,
    max_overflow=10,
    pool_pre_ping=True,     # Recycles stale connections automatically
    echo=not settings.is_production,  # Log SQL in development only
)

# ── Session Factory ───────────────────────────────────────────────────────────

async_session: async_sessionmaker[AsyncSession] = async_sessionmaker(
    engine,
    expire_on_commit=False,  # Keep objects accessible after commit (important for async)
    autoflush=False,
)

# ── Declarative Base ──────────────────────────────────────────────────────────

class Base(DeclarativeBase):
    """
    All ORM models inherit from this base.
    Import this in alembic/env.py so Alembic sees all table metadata.
    """
    pass


# ── FastAPI Dependency ────────────────────────────────────────────────────────

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    Yields a managed AsyncSession per request.
    Commits on success, rolls back on exception, and guarantees session.close()
    in a finally block to prevent connection pool exhaustion.

    Example:
        async def my_route(db: AsyncSession = Depends(get_db)):
            ...
    """
    async with async_session() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
