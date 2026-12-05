"""HTTP interface for the weather risk demonstrator."""

import asyncio
import hmac
import logging
import os
import re
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator

from app.weather_risk import service, team
from app.weather_risk.chat_events import EventStream, WorkflowEvent, replay
from app.weather_risk.settings import Settings, load_settings
from app.weather_risk.simulated import SCENARIOS
from app.weather_risk.state import RequestInfo, WeatherRiskWorkflowState
from app.weather_risk.storage import Store, StoreConflict, StoreNotFound, configured_store
from app.weather_risk.workflow import WorkflowResult, analyze

logger = logging.getLogger(__name__)
weather_risk_router = APIRouter(prefix="/api/v1", tags=["weather risk"])


class AnalysisRequest(BaseModel):
    place: str = Field(min_length=2, max_length=100)

    @field_validator("place", mode="before")
    @classmethod
    def strip_place(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class TeamAnalysisRequest(AnalysisRequest):
    question: str = Field(default="", max_length=300)
    # None uses WEATHER_PROVIDER. "simulated" produces clearly labelled SIMULATED DATA.
    data_source: Literal["real", "simulated"] | None = None
    scenario: str = "calm"

    @field_validator("scenario")
    @classmethod
    def known_scenario(cls, value: str) -> str:
        if value not in SCENARIOS:
            raise ValueError("Unknown simulation scenario")
        return value


class ChatAnalysisRequest(TeamAnalysisRequest):
    """A place typed into the chat. It is checked here, with a clear message, before any run starts."""

    place: str = Field(default="", max_length=500)


INVALID_PLACE_MESSAGE = (
    "Ungültiger Ort. Bitte einen Schweizer Ort oder eine Postleitzahl eingeben (2–100 Zeichen), "
    "z. B. Bern. Es wurde kein Workflow gestartet."
)


@weather_risk_router.post("/weather-risk", response_model=WorkflowResult)
async def analyze_weather_risk(request: AnalysisRequest) -> WorkflowResult:
    return await analyze(request.place)


def require_demo_token(x_weather_risk_token: str | None = Header(default=None)) -> None:
    """Optional shared token. Without WEATHER_RISK_DEMO_TOKEN the API is open (local demo)."""
    expected = os.getenv("WEATHER_RISK_DEMO_TOKEN", "")
    if not expected:
        return
    if not x_weather_risk_token or not hmac.compare_digest(
        expected.encode("utf-8"), x_weather_risk_token.encode("utf-8")
    ):
        raise HTTPException(status_code=401, detail="Ungueltiges oder fehlendes Demo-Token.")


def get_store() -> Store:
    try:
        return configured_store()
    except Exception as exc:
        logger.exception("Weather-risk storage configuration failed")
        raise HTTPException(status_code=503, detail="Workflow-Speicher nicht verfuegbar.") from exc


def get_settings() -> Settings:
    try:
        return load_settings()
    except ValueError as exc:
        logger.error("Invalid weather-risk configuration: %s", exc)
        raise HTTPException(status_code=503, detail="Weather-Risk-Konfiguration ist ungueltig.") from exc


async def store_call(operation, *args):
    try:
        return await asyncio.to_thread(operation, *args)
    except StoreNotFound as exc:
        raise HTTPException(status_code=404, detail="Workflow nicht gefunden.") from exc
    except StoreConflict as exc:
        raise HTTPException(status_code=409, detail="Workflow wurde bereits geaendert.") from exc
    except Exception as exc:
        logger.exception("Weather-risk storage operation failed")
        raise HTTPException(status_code=503, detail="Workflow-Speicher nicht verfuegbar.") from exc


async def run_team(
    info: RequestInfo, store: Store, settings: Settings, previous_id: str | None = None,
    state: WeatherRiskWorkflowState | None = None,
) -> WeatherRiskWorkflowState:
    """Persist before and after the run (shared logic in ``service``), mapping storage errors to HTTP."""
    try:
        result, _ = await service.run_and_persist(info, store, settings, previous_id=previous_id, state=state)
    except StoreConflict as exc:
        raise HTTPException(status_code=409, detail="Workflow wurde bereits geaendert.") from exc
    except Exception as exc:
        logger.exception("Weather-risk storage operation failed")
        raise HTTPException(status_code=503, detail="Workflow-Speicher nicht verfuegbar.") from exc
    return result


@weather_risk_router.post(
    "/weather-risk/team", response_model=WeatherRiskWorkflowState,
    dependencies=[Depends(require_demo_token)],
)
async def create_team_analysis(
    request: TeamAnalysisRequest, store: Store = Depends(get_store),
    settings: Settings = Depends(get_settings),
) -> WeatherRiskWorkflowState:
    return await run_team(_request_info(request, settings), store, settings)


def _request_info(request: TeamAnalysisRequest, settings: Settings) -> RequestInfo:
    provider = {"real": "mcp", "simulated": "simulated"}.get(request.data_source or "", settings.weather_provider)
    return RequestInfo(
        place=request.place, question=request.question.strip(), provider=provider,  # type: ignore[arg-type]
        scenario=request.scenario,
    )


# Running stream tasks are referenced here so they finish (and persist) even if the browser
# disconnects; the result can then be reloaded with GET .../events.
_STREAM_TASKS: set[asyncio.Task] = set()


def _sse(event: WorkflowEvent) -> str:
    return f"event: {event.event}\ndata: {event.model_dump_json()}\n\n"


def stream_team_run(
    state: WeatherRiskWorkflowState, store: Store, settings: Settings, previous_id: str | None = None,
) -> StreamingResponse:
    """Run the workflow and stream its validated events as Server-Sent Events.

    The stream only observes: the run itself is the same ``service.run_and_persist`` call as
    for POST /weather-risk/team. Errors reach the browser as a generic STREAM_ERROR event.
    """
    queue: asyncio.Queue[WorkflowEvent | None] = asyncio.Queue()
    events = EventStream(state.workflow_id, queue.put_nowait)
    events.started(state)

    async def work() -> None:
        try:
            result, _ = await service.run_and_persist(
                state.request, store, settings, previous_id=previous_id, state=state, events=events,
            )
            events.finished(result, settings.max_reanalyses)
        except Exception:
            logger.exception("Weather-risk streaming run failed")
            events.error("Workflow konnte nicht gespeichert oder ausgeführt werden. Details nur im Server-Log.")
        finally:
            queue.put_nowait(None)

    task = asyncio.create_task(work())
    _STREAM_TASKS.add(task)
    task.add_done_callback(_STREAM_TASKS.discard)

    async def body():
        while (event := await queue.get()) is not None:
            yield _sse(event)

    return StreamingResponse(
        body(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@weather_risk_router.post("/weather-risk/team/stream", dependencies=[Depends(require_demo_token)])
async def stream_team_analysis(
    request: ChatAnalysisRequest, store: Store = Depends(get_store),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    """Start a workflow and stream its step events (text/event-stream) for the chat view.

    The place is checked with the workflow's own input validation first; an invalid place is
    answered with 422 and a readable message, and no workflow is created.
    """
    problem = team.input_problem(request.place, request.question)
    if problem:
        detail = INVALID_PLACE_MESSAGE if problem == "Ungültiger Ort." else problem + " Es wurde kein Workflow gestartet."
        raise HTTPException(status_code=422, detail=detail)
    return stream_team_run(team.create_state(_request_info(request, settings), settings), store, settings)


@weather_risk_router.get(
    "/weather-risk/team/{workflow_id}", response_model=WeatherRiskWorkflowState,
    dependencies=[Depends(require_demo_token)],
)
async def get_team_analysis(workflow_id: UUID, store: Store = Depends(get_store)) -> WeatherRiskWorkflowState:
    data = await store_call(store.get, str(workflow_id))
    return WeatherRiskWorkflowState.model_validate(data)


@weather_risk_router.get(
    "/weather-risk/team/{workflow_id}/events", response_model=list[WorkflowEvent],
    dependencies=[Depends(require_demo_token)],
)
async def replay_team_events(
    workflow_id: UUID, store: Store = Depends(get_store), settings: Settings = Depends(get_settings),
) -> list[WorkflowEvent]:
    """The chat events of a stored workflow, derived from its state (reload, after a decision)."""
    data = await store_call(store.get, str(workflow_id))
    return replay(WeatherRiskWorkflowState.model_validate(data), settings.max_reanalyses)


_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", re.IGNORECASE)


class ApprovalRequest(BaseModel):
    action: Literal["APPROVE", "REJECT", "REQUEST_REANALYSIS"]
    expected_version: int = Field(ge=1)
    # Optional, recommended for REJECT and REQUEST_REANALYSIS. Stored in the audit trail.
    comment: str = Field(default="", max_length=500)

    @field_validator("comment")
    @classmethod
    def no_personal_data(cls, value: str) -> str:
        value = " ".join(value.split())
        if _EMAIL.search(value):
            raise ValueError("Bitte keine personenbezogenen Daten (z. B. E-Mail-Adressen) im Kommentar.")
        return value


@weather_risk_router.post(
    "/weather-risk/team/{workflow_id}/approval", response_model=WeatherRiskWorkflowState,
    dependencies=[Depends(require_demo_token)],
)
async def approve_team_analysis(
    workflow_id: UUID, request: ApprovalRequest, store: Store = Depends(get_store),
    settings: Settings = Depends(get_settings),
) -> WeatherRiskWorkflowState:
    data = await store_call(store.get, str(workflow_id))
    state = WeatherRiskWorkflowState.model_validate(data)
    if state.version != request.expected_version or state.workflow_status != "WAITING_FOR_HUMAN_APPROVAL":
        raise HTTPException(status_code=409, detail="Workflow ist nicht in dieser Version freigabefaehig.")
    if request.action == "REQUEST_REANALYSIS" and state.reanalysis_round >= settings.max_reanalyses:
        raise HTTPException(
            status_code=409,
            detail=f"Maximale Anzahl Neuanalysen ({settings.max_reanalyses}) erreicht. Bitte APPROVE oder REJECT.",
        )
    team.apply_human_decision(state, request.action, request.comment)
    await store_call(store.update, state.model_dump(mode="json"), request.expected_version)
    return state


@weather_risk_router.post(
    "/weather-risk/team/{workflow_id}/reanalysis", response_model=WeatherRiskWorkflowState,
    dependencies=[Depends(require_demo_token)],
)
async def reanalyze_team(
    workflow_id: UUID, store: Store = Depends(get_store), settings: Settings = Depends(get_settings),
) -> WeatherRiskWorkflowState:
    previous, successor = await claim_reanalysis(workflow_id, store, settings)
    return await run_team(previous.request, store, settings, previous.workflow_id, state=successor)


@weather_risk_router.post("/weather-risk/team/{workflow_id}/reanalysis/stream", dependencies=[Depends(require_demo_token)])
async def stream_reanalysis(
    workflow_id: UUID, store: Store = Depends(get_store), settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    """Start the requested reanalysis and stream it; the chat shows it as a new run."""
    previous, successor = await claim_reanalysis(workflow_id, store, settings)
    return stream_team_run(successor, store, settings, previous.workflow_id)


async def claim_reanalysis(
    workflow_id: UUID, store: Store, settings: Settings,
) -> tuple[WeatherRiskWorkflowState, WeatherRiskWorkflowState]:
    """Check and claim a requested reanalysis; returns (previous, successor state)."""
    data = await store_call(store.get, str(workflow_id))
    previous = WeatherRiskWorkflowState.model_validate(data)
    if previous.workflow_status != "REANALYSIS_REQUESTED" or previous.successor_workflow_id:
        raise HTTPException(status_code=409, detail="Keine erneute Analyse angefordert oder bereits gestartet.")
    if previous.reanalysis_round >= settings.max_reanalyses:
        raise HTTPException(status_code=409, detail=f"Maximale Anzahl Neuanalysen ({settings.max_reanalyses}) erreicht.")
    successor = team.create_state(previous.request, settings)
    successor.previous_workflow_id = previous.workflow_id
    successor.reanalysis_round = previous.reanalysis_round + 1
    # Claim the request atomically first: a concurrent second start fails with 409.
    previous.successor_workflow_id = successor.workflow_id
    previous.record("HUMAN", "reanalysis:started", f"Nachfolger={successor.workflow_id}")
    previous.version += 1
    await store_call(store.update, previous.model_dump(mode="json"), previous.version - 1)
    return previous, successor
