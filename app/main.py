from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

import redis
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api import dash_metrics, dash_panel
from app.config import get_settings
from app.services import audit, calc_registry
from app.services.cache import build_cache
from app.services.errors import DomainError


def build_cache_client() -> Any:
    settings = get_settings()
    try:
        client = redis.Redis.from_url(settings.redis_url, decode_responses=True)
        client.ping()
        return client
    except Exception:
        # The dashboard layer keeps working (uncached) when Redis is absent.
        import fakeredis

        return fakeredis.FakeRedis(decode_responses=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    calc_registry.assert_registry_healthy()
    if not hasattr(app.state, "dash_cache"):
        app.state.dash_cache = build_cache(build_cache_client(), get_settings().dash_cache_ttl_seconds)
    if not hasattr(app.state, "audit_sink"):
        audit.set_audit_sink(None)
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="Membership space metric definition service",
        version="1.0.0",
        lifespan=lifespan,
    )

    @app.exception_handler(DomainError)
    async def _domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.as_detail()})

    app.include_router(dash_metrics.router)
    app.include_router(dash_panel.router)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "version": app.version}

    return app


app = create_app()
