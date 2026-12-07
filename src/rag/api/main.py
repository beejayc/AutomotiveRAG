"""FastAPI application factory, CORS configuration, and exception handlers.

Provides ``create_app(...)`` for dependency-injected testing and a module-level
``app`` instance for production deployment via::

    uvicorn rag.api.main:app --host 0.0.0.0 --port ${PORT:-8000}
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from rag.api.dependencies import (
    AppContainer,
    build_app_container,
    close_app_container,
)
from rag.api.routes import limiter, router
from rag.config import RagSettings, get_settings

logger = logging.getLogger(__name__)

DEFAULT_CORS_ORIGINS: list[str] = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "https://autosafety-intelligence.vercel.app",
]


def _resolve_cors_origins(explicit_origins: list[str] | None = None) -> list[str]:
    """Build the allowed CORS origin list from explicit overrides and environment.

    Reads optional comma-separated ``CORS_ALLOW_ORIGINS`` from the environment
    and merges with ``DEFAULT_CORS_ORIGINS`` without duplicates.

    Args:
        explicit_origins: Optional explicit list of allowed origins.

    Returns:
        Deduplicated list of allowed origin strings.
    """
    origins = list(explicit_origins if explicit_origins is not None else DEFAULT_CORS_ORIGINS)
    env_raw = os.getenv("CORS_ALLOW_ORIGINS", "")
    for entry in env_raw.split(","):
        cleaned = entry.strip()
        if cleaned and cleaned not in origins:
            origins.append(cleaned)
    return origins


def create_app(
    *,
    settings: RagSettings | None = None,
    container: AppContainer | None = None,
    allowed_origins: list[str] | None = None,
) -> FastAPI:
    """Create and configure the AutoSafety Intelligence FastAPI application.

    Args:
        settings: Optional ``RagSettings`` override (defaults to ``get_settings()``).
        container: Optional pre-built ``AppContainer`` injected directly for
            offline unit tests (skips building live clients in lifespan).
        allowed_origins: Optional explicit CORS origin allow-list.

    Returns:
        Configured ``FastAPI`` application instance.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """Manage startup initialization and graceful shutdown of app dependencies."""
        if container is not None:
            app.state.container = container
            yield
            return

        active_settings = settings or get_settings()
        built = await build_app_container(active_settings)
        app.state.container = built
        try:
            yield
        finally:
            await close_app_container(built)

    application = FastAPI(
        title="AutoSafety Intelligence API",
        version="1.0.0",
        description=(
            "Agentic RAG backend for U.S. automotive safety intelligence "
            "(NHTSA Recalls, Investigations, TSBs, Complaints & OBD-II DTCs)."
        ),
        lifespan=lifespan,
    )

    # Rate limiting (slowapi)
    application.state.limiter = limiter
    application.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    # CORS allowing Vercel frontend (incl. preview deployments) and local dev
    application.add_middleware(
        CORSMiddleware,
        allow_origins=_resolve_cors_origins(allowed_origins),
        allow_origin_regex=r"https://.*\.vercel\.app",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.exception_handler(ValueError)
    async def value_error_handler(_request: Request, exc: ValueError) -> JSONResponse:
        """Return HTTP 400 JSON for uncaught domain ``ValueError`` exceptions."""
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": str(exc)},
        )

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(
        _request: Request, exc: Exception
    ) -> JSONResponse:
        """Return a sanitized HTTP 500 JSON payload for unexpected server errors."""
        logger.exception("Unhandled server exception: %s", exc)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal server error."},
        )

    application.include_router(router)
    return application


app = create_app()
