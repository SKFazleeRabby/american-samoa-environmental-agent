"""Run: uv run uvicorn api.main:app --app-dir src --host 127.0.0.1 --port 8000."""
import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from api.routers import catalog, chat, dashboard, explorer
from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.services.dashboard_service import DashboardService, UnknownStationError
from ai_drought_agent.app.services.chat_service import ChatService


def database_ready():
    engine = create_engine(make_url(settings.database_url).set(drivername="postgresql+psycopg"),
                           connect_args={"connect_timeout": settings.database_connect_timeout_seconds})
    try:
        with engine.connect() as connection:
            connection.execute(text("SET LOCAL statement_timeout = '5000'"))
            connection.execute(text("SELECT 1"))
    finally:
        engine.dispose()


def create_app():
    app = FastAPI(title="American Samoa Drought Agent API", version="1.1.0",
                  description="Database-backed dashboard, explorer and routed AI chat. Dates are inclusive completed American Samoa local dates. All measurements come from the database.")
    app.state.chat_service = ChatService(
        max_sessions=settings.api_chat_max_sessions,
        ttl_seconds=settings.api_chat_session_ttl_seconds,
        max_turns=settings.api_chat_max_turns,
        recursion_limit=max(4, settings.max_agent_steps * 2 + 2),
    )
    app.state.dashboard_service = DashboardService(cache_seconds=settings.dashboard_cache_seconds,
        cache_max_entries=settings.dashboard_cache_max_entries)
    app.add_middleware(CORSMiddleware, allow_origins=settings.api_cors_origins,
                       allow_methods=["GET", "POST", "DELETE"], allow_headers=["Accept", "Content-Type"], allow_credentials=False)
    app.include_router(catalog.router, prefix="/api/v1")
    app.include_router(dashboard.router, prefix="/api/v1")
    app.include_router(explorer.router, prefix="/api/v1")
    app.include_router(chat.router, prefix="/api/v1")

    @app.exception_handler(UnknownStationError)
    async def unknown_station(request: Request, exc: UnknownStationError):
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(ValueError)
    async def invalid_request(request: Request, exc: ValueError):
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError):
        logging.getLogger(__name__).warning("Dashboard database unavailable: %s", type(exc).__name__)
        return JSONResponse(status_code=503, content={"detail": "Database is temporarily unavailable."})

    @app.get("/health", tags=["Health"])
    def health():
        return {"status": "ok", "service": "drought-dashboard-api"}

    @app.get("/ready", tags=["Health"])
    def ready():
        try:
            database_ready()
        except SQLAlchemyError:
            return JSONResponse(status_code=503, content={"status": "unavailable", "database": "unavailable"})
        return {"status": "ok", "database": "ok"}

    return app


app = create_app()
