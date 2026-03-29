"""Async SQLAlchemy engine and session factory.

Author: Leif Naess
"""

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


def create_engine(database_url: str, **kwargs: object) -> AsyncEngine:
    """Create an async SQLAlchemy engine.

    Author: Leif Naess
    """
    defaults: dict[str, object] = {"echo": False}
    if "sqlite" not in database_url:
        defaults["pool_size"] = 5
        defaults["max_overflow"] = 10
    defaults.update(kwargs)
    return create_async_engine(database_url, **defaults)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create an async session factory bound to the given engine.

    Author: Leif Naess
    """
    return async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )


async def get_session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[AsyncSession]:
    """Yield an async session, ensuring cleanup on exit.

    Author: Leif Naess
    """
    async with session_factory() as session:
        yield session
