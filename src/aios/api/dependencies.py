"""Shared FastAPI dependencies — database session and Redis client.

Author: Leif Naess
"""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = logging.getLogger(__name__)

_session_factory: async_sessionmaker[AsyncSession] | None = None
_redis: Redis | None = None  # type: ignore[type-arg]


def set_session_factory(factory: async_sessionmaker[AsyncSession]) -> None:
    """Store the session factory for dependency injection.

    Author: Leif Naess
    """
    global _session_factory
    _session_factory = factory


def set_redis_client(redis: Redis) -> None:  # type: ignore[type-arg]
    """Store the Redis client for dependency injection.

    Author: Leif Naess
    """
    global _redis
    _redis = redis


@asynccontextmanager
async def get_db_session() -> AsyncGenerator[AsyncSession]:
    """Yield a database session from the stored factory.

    Author: Leif Naess
    """
    if _session_factory is None:
        raise RuntimeError("Database session factory not initialized")
    async with _session_factory() as session:
        yield session


def get_db_session_factory() -> async_sessionmaker[AsyncSession] | None:
    """Return the stored session factory, or None if not initialized.

    Author: Leif Naess
    """
    return _session_factory


def get_redis_client() -> Redis | None:  # type: ignore[type-arg]
    """Return the stored Redis client, or None if not configured.

    Author: Leif Naess
    """
    return _redis
