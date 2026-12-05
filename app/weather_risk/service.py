"""Run a workflow and persist it. Shared by the HTTP API and the chat agent."""

import asyncio
import logging

from app.weather_risk import team
from app.weather_risk.chat_events import EventStream
from app.weather_risk.settings import Settings
from app.weather_risk.state import RequestInfo, WeatherRiskWorkflowState
from app.weather_risk.storage import Store

logger = logging.getLogger(__name__)


async def run_and_persist(
    info: RequestInfo,
    store: Store | None,
    settings: Settings,
    *,
    previous_id: str | None = None,
    state: WeatherRiskWorkflowState | None = None,
    best_effort: bool = False,
    events: EventStream | None = None,
) -> tuple[WeatherRiskWorkflowState, bool]:
    """Save before and after the run, so a stored workflow can always be reloaded.

    Returns ``(state, persisted)``. With ``best_effort`` a storage problem does not abort the
    analysis (``persisted`` is then False and the result cannot be approved later); otherwise
    storage errors are raised.
    """
    state = state or team.create_state(info, settings)
    state.record("SYSTEM", "workflow:created", "Manuelle Demo-Anfrage")
    if previous_id:
        state.record("SYSTEM", "workflow:reanalysis", f"Vorgaenger={previous_id}")
    persisted = store is not None
    if store is not None:
        try:
            await asyncio.to_thread(store.create, state.model_dump(mode="json"))
        except Exception:
            if not best_effort:
                raise
            logger.warning("Workflow could not be stored; continuing without persistence", exc_info=True)
            persisted = False
    state = await team.analyze_team(state, settings=settings, events=events)
    state.version = 2
    if persisted and store is not None:
        try:
            await asyncio.to_thread(store.update, state.model_dump(mode="json"), 1)
        except Exception:
            if not best_effort:
                raise
            logger.warning("Workflow result could not be stored", exc_info=True)
            persisted = False
    return state, persisted
