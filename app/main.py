from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST
from sqlalchemy import select, text
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response as StarletteResponse

from app.api.routers import actions, admin, auth, chat, knowledge, public, tickets
from app.api.routers.public import _widget_response
from app.core.config import Settings, get_settings
from app.core.db import build_database
from app.core.errors import ApiError, register_exception_handlers
from app.core.logging import configure_logging, get_logger
from app.core.metrics import render_metrics
from app.core.middleware import RequestContextMiddleware
from app.models.tenant import Tenant
from app.schemas.admin import HealthResponse
from app.services.container import build_container, shutdown_container

APP_VERSION = "0.1.0"
API_PREFIX = "/api/v1"
log = get_logger(__name__)

PUBLIC_PATHS = ("/api/v1/public/", "/widget.js", "/api/v1/widget.js")


class TenantCORS(BaseHTTPMiddleware):
    """One authoritative CORS layer.

    Admin origins come from ``TP_CORS_ORIGINS`` (exact match, no wildcard in
    production). Public widget origins come from the tenant allow-list and are
    resolved from the publishable key. Keeping both rules in one middleware
    prevents duplicate ``Access-Control-Allow-Origin`` headers.
    """

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        origin = request.headers.get("origin")
        if path.startswith(PUBLIC_PATHS):
            allowed = await self._public_origin_allowed(request, origin)
        else:
            settings: Settings = request.app.state.settings
            allowed = bool(origin and origin in settings.cors_origins)

        if request.method == "OPTIONS":
            if not allowed:
                return JSONResponse(
                    {
                        "error": {
                            "code": "origin_not_allowed",
                            "message": "origin is not allowed",
                        }
                    },
                    status_code=403,
                )
            return StarletteResponse(status_code=204, headers=self._headers(origin or ""))

        response = await call_next(request)
        if allowed:
            response.headers["access-control-allow-origin"] = origin or ""
            response.headers["access-control-expose-headers"] = "x-request-id"
            existing = response.headers.get("vary")
            response.headers["vary"] = f"{existing}, Origin" if existing else "Origin"
        return response

    async def _public_origin_allowed(self, request: Request, origin: str | None) -> bool:
        if not origin:
            return False
        key = request.headers.get("x-publishable-key") or request.query_params.get("key")
        container = getattr(request.app.state, "container", None)
        if not key or container is None:
            return False
        try:
            async with container.db.session() as session:
                tenant = (
                    await session.execute(select(Tenant).where(Tenant.publishable_key == key))
                ).scalar_one_or_none()
                if tenant is None:
                    return False
                origins = list(tenant.allowed_origins or [])
                return origin in origins or (not origins and container.settings.env != "prod")
        except Exception:
            return False

    @staticmethod
    def _headers(origin: str) -> dict[str, str]:
        return {
            "access-control-allow-origin": origin,
            "access-control-allow-methods": "GET, POST, OPTIONS",
            "access-control-allow-headers": (
                "content-type, x-publishable-key, authorization, idempotency-key"
            ),
            "access-control-max-age": "600",
            "vary": "Origin",
        }


def _local_or_token(request: Request, settings: Settings, authorization: str | None) -> bool:
    if settings.metrics_token and authorization == f"Bearer {settings.metrics_token}":
        return True
    host = request.client.host if request.client else ""
    if host in {"127.0.0.1", "::1", "testclient"}:
        return True
    return settings.env != "prod"


def _metrics_caller(request: Request, settings: Settings, authorization: str | None) -> bool:
    # A configured token is authoritative: never let a local/proxied caller skip
    # it, otherwise a reverse proxy would expose metrics to the public internet.
    if settings.metrics_token:
        return authorization == f"Bearer {settings.metrics_token}"
    return _local_or_token(request, settings, authorization)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings.ensure_dirs()
        if settings.sentry_dsn:
            try:
                import sentry_sdk

                sentry_sdk.init(dsn=settings.sentry_dsn, environment=settings.env)
            except ImportError:
                pass
        database = build_database(settings)
        # Only the test harness may create schema implicitly. Development and
        # production both run ``alembic upgrade head`` so migrations are
        # exercised before the app starts.
        if settings.env == "test":
            await database.create_all()
        container = await build_container(settings, db=database)
        app.state.container = container
        for warning in settings.startup_warnings():
            log.warning("startup_warning", detail=warning)
        log.info(
            "startup",
            env=settings.env,
            queue=container.queue_backend,
            llm=settings.llm_provider,
            embeddings=settings.embedding_provider,
            database=database.dialect,
        )
        yield
        await shutdown_container(container)

    app = FastAPI(
        title="TicketPilot",
        description="Multi-tenant AI after-sales agent with human approval for write actions.",
        version=APP_VERSION,
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url=None,
    )
    app.state.settings = settings
    register_exception_handlers(app)

    app.add_middleware(TenantCORS)
    app.add_middleware(RequestContextMiddleware)

    for module in (auth, knowledge, chat, tickets, actions, admin, public):
        app.include_router(module.router, prefix=API_PREFIX)

    @app.get("/", include_in_schema=False)
    async def root() -> dict:
        return {"name": "TicketPilot", "version": APP_VERSION, "docs": "/docs"}

    @app.get("/health/live", tags=["health"])
    async def liveness() -> dict:
        return {"status": "ok"}

    @app.get("/health/ready", response_model=HealthResponse, tags=["health"])
    @app.get("/health", response_model=HealthResponse, tags=["health"], include_in_schema=False)
    @app.get("/api/v1/health", response_model=HealthResponse, tags=["health"])
    async def readiness(
        request: Request, authorization: str | None = Header(default=None)
    ) -> HealthResponse:
        if not _local_or_token(request, settings, authorization):
            raise ApiError(403, "forbidden", "health details are restricted to internal callers")
        container = request.app.state.container
        database = "ok"
        try:
            async with container.db.session() as session:
                await session.execute(text("SELECT 1"))
        except Exception:
            database = "error"
        status = "ok" if database == "ok" else "degraded"
        return HealthResponse(
            status=status,
            version=APP_VERSION,
            env=settings.env,
            database=database,
            queue=container.queue_backend,
            llm=settings.llm_provider,
            embeddings=settings.embedding_provider,
        )

    app.add_api_route(
        "/api/v1/widget.js", _widget_response, methods=["GET"], include_in_schema=False
    )
    app.add_api_route("/widget.js", _widget_response, methods=["GET"], include_in_schema=False)

    @app.get("/metrics", include_in_schema=False)
    async def metrics(
        request: Request, authorization: str | None = Header(default=None)
    ) -> Response:
        if not _metrics_caller(request, settings, authorization):
            raise ApiError(403, "forbidden", "metrics are restricted to internal callers")
        return Response(render_metrics(), media_type=CONTENT_TYPE_LATEST)

    dist = Path(__file__).resolve().parents[1] / "web" / "dist"
    if dist.exists():
        from starlette.staticfiles import StaticFiles

        app.mount("/admin", StaticFiles(directory=dist, html=True), name="admin-ui")

    return app


app = create_app()
