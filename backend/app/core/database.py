from collections.abc import AsyncGenerator
from typing import Any

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings

# Primary async database engine
engine: AsyncEngine = create_async_engine(
    settings.SQLALCHEMY_DATABASE_URI,
    pool_size=settings.DATABASE_POOL_SIZE,
    max_overflow=settings.DATABASE_MAX_OVERFLOW,
    echo=settings.DATABASE_ECHO,
    pool_pre_ping=True,  # Heartbeat query to drop stale connection sockets
)

# Async session factory
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
)


def worker_sessionmaker() -> async_sessionmaker[AsyncSession]:
    """
    Session factory for Celery tasks. Each task runs in a fresh event loop via
    ``asyncio.run()``; pooled asyncpg connections are bound to the loop that created
    them, so workers use NullPool (one short-lived connection per task) instead.
    """
    from sqlalchemy.pool import NullPool

    worker_engine = create_async_engine(
        settings.SQLALCHEMY_DATABASE_URI,
        poolclass=NullPool,
        echo=settings.DATABASE_ECHO,
    )
    return async_sessionmaker(bind=worker_engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    """Base declarative class for all SQLAlchemy ORM models."""

    pass


async def get_db() -> AsyncGenerator[AsyncSession, Any]:
    """
    FastAPI dependency yielding an isolated asynchronous database session.
    Automatically handles session closing and cleanly rolls back uncommitted
    mutations if an unhandled exception bubbles up.
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
