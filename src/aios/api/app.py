"""FastAPI application factory.

Author: Leif Naess
"""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis

from aios.api.auth import AuthMiddleware
from aios.api.dependencies import set_redis_client, set_session_factory
from aios.api.routes import auth, chat, documents, health, telegram, webhooks
from aios.config import Settings
from aios.database import create_engine, create_session_factory

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Initialize and tear down database engine and Redis pool.

    Author: Leif Naess
    """
    settings: Settings = app.state.settings

    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    set_session_factory(session_factory)
    logger.info("Database engine initialized")

    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    set_redis_client(redis)
    logger.info("Redis client initialized")

    yield

    await redis.aclose()
    logger.info("Redis client closed")
    await engine.dispose()
    logger.info("Database engine disposed")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application.

    Author: Leif Naess
    """
    if settings is None:
        settings = Settings()  # type: ignore[call-arg]

    show_docs = settings.aios_env == "development"

    app = FastAPI(
        title="AIOS",
        version="0.1.0",
        docs_url="/docs" if show_docs else None,
        redoc_url="/redoc" if show_docs else None,
        lifespan=lifespan,
    )
    app.state.settings = settings

    # CORS for frontend dev server
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Auth middleware (skips public routes)
    if settings.admin_password:
        app.add_middleware(AuthMiddleware)

    # Routes
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(chat.router)
    app.include_router(documents.router)
    app.include_router(webhooks.router)
    app.include_router(telegram.router)

    return app
