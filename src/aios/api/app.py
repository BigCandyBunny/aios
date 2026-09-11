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
from aios.api.metrics_middleware import MetricsMiddleware
from aios.api.routes import (
    agent,
    articles,
    auth,
    briefings,
    chat,
    context,
    documents,
    health,
    telegram,
    webhooks,
)
from aios.config import Settings
from aios.context.hub import ContextHub
from aios.context.loader import ContextLoader
from aios.database import create_engine, create_session_factory
from aios.logging_config import setup_logging
from aios.services.model_router import ModelRouter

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

    # Model router singleton
    app.state.model_router = ModelRouter.from_settings(settings)
    logger.info("Model router initialized")

    # Context hub singleton
    if settings.context_hub_repo_url:
        hub = ContextHub(settings.context_hub_repo_url, settings.context_hub_local_path)
        app.state.context_hub = hub
        app.state.context_loader = ContextLoader(hub)
        logger.info("Context hub initialized: %s", settings.context_hub_repo_url)
    else:
        app.state.context_hub = None
        app.state.context_loader = None

    yield

    await app.state.model_router.aclose()
    logger.info("Model router closed")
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

    json_logging = settings.aios_env != "development"
    setup_logging(log_level=settings.log_level, json_output=json_logging)

    show_docs = settings.aios_env == "development"

    app = FastAPI(
        title="AIOS",
        version="0.1.0",
        docs_url="/docs" if show_docs else None,
        redoc_url="/redoc" if show_docs else None,
        lifespan=lifespan,
    )
    app.state.settings = settings

    # CORS — configurable via CORS_ORIGINS env var (comma-separated)
    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Metrics middleware (must be outermost to capture all requests)
    app.add_middleware(MetricsMiddleware)

    # Auth middleware (skips public routes)
    if settings.admin_password:
        app.add_middleware(AuthMiddleware)

    # Routes
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(chat.router)
    app.include_router(documents.router)
    app.include_router(articles.router)
    app.include_router(briefings.router)
    app.include_router(context.router)
    app.include_router(webhooks.router)
    app.include_router(telegram.router)
    app.include_router(agent.router)

    return app
