"""FastAPI application factory."""

from contextlib import asynccontextmanager
from urllib.parse import quote
from pathlib import Path

import structlog
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from app.api.v1.agent_router import agent_router
from app.api.v1.weather_risk_router import weather_risk_router
from app.api.v1.chat_translation_router import chat_translation_router
from app.api.v1.places_router import places_router
from app.api.v1.ws_router import ws_router
from app.telemetry import configure_telemetry

logger = structlog.get_logger(__name__)
WEATHER_RISK_AGENT_ID = "weather_risk_agent"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan – startup / shutdown hooks."""
    logger.info("FastAPI application starting")
    yield
    logger.info("FastAPI application shutting down")


def create_app() -> FastAPI:
    """Factory that builds and returns the FastAPI application."""

    app = FastAPI(
        title="Agentic AI Engineering",
        description="Chat with AI agent teams via WebSocket.",
        version="0.1.0",
        lifespan=lifespan,
    )

    # ── OpenTelemetry → Cloud Trace (no-op locally unless OTEL_ENABLED=true) ─
    configure_telemetry(app)

    ui_dir = Path(__file__).resolve().parent.parent / "ui"

    # ── Old direct entry points of the weather risk app → the agent in the chat ─
    # The Weather Risk Management KI-Agent is only reachable next to the chat at /.
    # Registered before the static mount so they take precedence over it.

    @app.get("/static/weather_risk.html", include_in_schema=False)
    @app.get("/weather-risk", include_in_schema=False)
    @app.get("/agents/weather-risk", include_in_schema=False)
    async def old_weather_risk_entry(request: Request):
        target = f"/?agent={WEATHER_RISK_AGENT_ID}"
        workflow_id = request.query_params.get("id") or request.query_params.get("workflow_id")
        if workflow_id:  # old links to a stored workflow open it in the chat
            target += f"&workflow_id={quote(workflow_id)}"
        return RedirectResponse(target, status_code=307)

    @app.get("/agents", include_in_schema=False)
    async def old_agents_overview():
        """The former agent overview: all agents are listed next to the chat."""
        return RedirectResponse("/", status_code=307)

    # ── Mount static assets (CSS, JS, images) ─────────────────────────────

    app.mount("/static", StaticFiles(directory=str(ui_dir)), name="static")

    # ── Agent listing router (GET /api/v1/agents) ────────────────────────
    
    app.include_router(agent_router)
    app.include_router(weather_risk_router)
    app.include_router(chat_translation_router)
    app.include_router(places_router)

    # ── WebSocket chat router ──────────────────────────────────────────────

    app.include_router(ws_router)

    # ── Serve the chat HTML page at / ──────────────────────────────────────

    @app.get("/", response_class=HTMLResponse)
    async def chat_page():
        """Serve the single-page chat interface."""
        html_path = ui_dir / "chat.html"
        return HTMLResponse(content=html_path.read_text(encoding="utf-8"))

    # ── Health-check ───────────────────────────────────────────────────────

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon():
        return Response(status_code=204)

    return app
