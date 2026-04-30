"""Shared test fixtures.

Author: Leif Naess
"""

import os
from collections.abc import AsyncGenerator

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from aios.database import create_engine, create_session_factory
from aios.models import Base


@pytest.fixture(autouse=True)
def _set_test_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure test environment variables are set."""
    monkeypatch.setenv("AIOS_ENV", "test")
    monkeypatch.setenv("POSTGRES_PASSWORD", "testpassword")
    monkeypatch.setenv("REDIS_PASSWORD", "testpassword")


@pytest.fixture
def test_database_url() -> str:
    """Return a database URL for testing, using env or SQLite fallback."""
    return os.environ.get(
        "TEST_DATABASE_URL",
        "sqlite+aiosqlite:///",
    )


@pytest.fixture
async def engine(test_database_url: str) -> AsyncGenerator[AsyncEngine]:
    """Create a test database engine and tables.

    SQLite has no notion of Postgres schemas, so the homelab tables
    (declared with ``schema="homelab"``) are translated to the default
    schema for the duration of the test session.
    """
    eng = create_engine(test_database_url)
    if "sqlite" in test_database_url:
        eng = eng.execution_options(  # type: ignore[assignment]
            schema_translate_map={"homelab": None}
        )
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await eng.dispose()


@pytest.fixture
async def session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create a session factory bound to the test engine."""
    return create_session_factory(engine)


@pytest.fixture
async def session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[AsyncSession]:
    """Yield a test database session."""
    async with session_factory() as sess:
        yield sess
