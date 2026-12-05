"""HTTP interface for the weather risk demonstrator."""

import asyncio
import hmac
import logging
import os
import re
import time
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator

from app.weather_risk import service, team, translation, workflow
from app.weather_risk.chat_events import EventStream, WorkflowEvent, replay
from app.weather_risk.settings import Settings, load_settings
from app.weather_risk.simulated import SCENARIOS, resolve_place
from app.weather_risk.state import LocationRef, OutputLanguage, RequestInfo, WeatherRiskWorkflowState
from app.weather_risk.storage import Store, StoreConflict, StoreNotFound, configured_store
from app.weather_risk.workflow import WorkflowResult, analyze

logger = logging.getLogger(__name__)
weather_risk_router = APIRouter(prefix="/api/v1", tags=["weather risk"])


def api_error(status: int, code: str, **params) -> HTTPException:
    """Errors are codes (plus parameters); the browser shows them in the user's language."""
    return HTTPException(status_code=status, detail={"code": code, "params": params})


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
    # Language of the agents' free text (summary, evidence, unknowns …); codes stay English.
    output_language: OutputLanguage = "de"
    # Places chosen in the chat's place search (chips). The workflow analyses ``place``; the
    # first location's coordinates are stored and resolve an ambiguous Swiss place name.
    locations: list[LocationRef] = Field(default_factory=list, max_length=5)

    @field_validator("scenario")
    @classmethod
    def known_scenario(cls, value: str) -> str:
        if value not in SCENARIOS:
            raise ValueError("UNKNOWN_SCENARIO")
        return value


class ChatAnalysisRequest(TeamAnalysisRequest):
    """A place typed into the chat. It is checked here, with a clear message, before any run starts."""

    place: str = Field(default="", max_length=500)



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
        raise api_error(401, "TOKEN_INVALID")


def get_store() -> Store:
    try:
        return configured_store()
    except Exception as exc:
        logger.exception("Weather-risk storage configuration failed")
        raise api_error(503, "STORE_UNAVAILABLE") from exc


def get_settings() -> Settings:
    try:
        return load_settings()
    except ValueError as exc:
        logger.error("Invalid weather-risk configuration: %s", exc)
        raise api_error(503, "CONFIG_INVALID") from exc


async def store_call(operation, *args):
    try:
        return await asyncio.to_thread(operation, *args)
    except StoreNotFound as exc:
        raise api_error(404, "WORKFLOW_NOT_FOUND") from exc
    except StoreConflict as exc:
        raise api_error(409, "WORKFLOW_CHANGED") from exc
    except Exception as exc:
        logger.exception("Weather-risk storage operation failed")
        raise api_error(503, "STORE_UNAVAILABLE") from exc


async def run_team(
    info: RequestInfo, store: Store, settings: Settings, previous_id: str | None = None,
    state: WeatherRiskWorkflowState | None = None,
) -> WeatherRiskWorkflowState:
    """Persist before and after the run (shared logic in ``service``), mapping storage errors to HTTP."""
    try:
        result, _ = await service.run_and_persist(info, store, settings, previous_id=previous_id, state=state)
    except StoreConflict as exc:
        raise api_error(409, "WORKFLOW_CHANGED") from exc
    except Exception as exc:
        logger.exception("Weather-risk storage operation failed")
        raise api_error(503, "STORE_UNAVAILABLE") from exc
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
        scenario=request.scenario, output_language=request.output_language,
        location=request.locations[0] if request.locations else None,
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
            events.error("errors.STREAM_FAILED")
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

    The place is checked first (the workflow's own input rule, then whether the provider knows
    it); an invalid or unknown place is answered with 422 and an error code, and no workflow is
    created.
    """
    info = _request_info(request, settings)
    problem = team.input_problem(request.place, request.question)
    if problem:
        raise api_error(422, "QUESTION_TOO_LONG" if problem == "Frage ist zu lang." else "INVALID_PLACE")
    if not await place_exists(info):
        raise api_error(422, "LOCATION_NOT_FOUND", place=request.place)
    return stream_team_run(team.create_state(info, settings), store, settings)


async def place_exists(info: RequestInfo) -> bool:
    """Is the place known to the provider? Checked before a workflow is created.

    Simulated data: the list of simulated places with their names in de/en/fr/ja. Real data:
    the same geocoding call the workflow makes (Open-Meteo knows de/fr/it/en/ja names); only a
    definite "not found" blocks the start, other provider errors are left to the workflow.
    """
    if info.provider == "simulated":
        return resolve_place(info.place) is not None
    try:
        raw = await workflow.fetch_weather(info.place, **team.near(info))
    except Exception:
        logger.warning("Place pre-check failed; the workflow will report the provider error")
        return True
    return not (raw.get("status") == "error" and raw.get("code") in ("place_not_found", "invalid_place"))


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
    # Optional, recommended for REJECT and REQUEST_REANALYSIS. Stored in the audit trail,
    # never translated; ui_language records the UI language at the time of the decision.
    comment: str = Field(default="", max_length=500)
    ui_language: OutputLanguage | None = None

    @field_validator("comment")
    @classmethod
    def no_personal_data(cls, value: str) -> str:
        value = " ".join(value.split())
        if _EMAIL.search(value):
            raise ValueError("COMMENT_PERSONAL_DATA")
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
        raise api_error(409, "NOT_WAITING_FOR_APPROVAL")
    if request.action == "REQUEST_REANALYSIS" and state.reanalysis_round >= settings.max_reanalyses:
        raise api_error(409, "REANALYSIS_LIMIT", max=settings.max_reanalyses)
    team.apply_human_decision(state, request.action, request.comment, request.ui_language)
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
        raise api_error(409, "REANALYSIS_NOT_REQUESTED")
    if previous.reanalysis_round >= settings.max_reanalyses:
        raise api_error(409, "REANALYSIS_LIMIT", max=settings.max_reanalyses)
    successor = team.create_state(previous.request, settings)
    successor.previous_workflow_id = previous.workflow_id
    successor.reanalysis_round = previous.reanalysis_round + 1
    # Claim the request atomically first: a concurrent second start fails with 409.
    previous.successor_workflow_id = successor.workflow_id
    previous.record("HUMAN", "reanalysis:started", f"Nachfolger={successor.workflow_id}")
    previous.version += 1
    await store_call(store.update, previous.model_dump(mode="json"), previous.version - 1)
    return previous, successor


# ---- display translation of agent texts (chat message category B) ----------------------------


class TranslationRequest(BaseModel):
    target_language: OutputLanguage


class TranslationResponse(BaseModel):
    workflow_id: str
    version: int
    source_language: OutputLanguage
    target_language: OutputLanguage
    status: translation.TranslationStatus
    cached: bool = False
    # key -> translated text; empty unless TRANSLATED (the browser then shows the original)
    texts: dict[str, str] = Field(default_factory=dict)


_TRANSLATION_LOCKS: dict[tuple[str, str], asyncio.Lock] = {}


def _cached(state: WeatherRiskWorkflowState, target: str) -> TranslationResponse | None:
    record = state.translations.get(target)
    if record is None:
        return None
    return TranslationResponse(
        workflow_id=state.workflow_id, version=state.version, source_language=state.request.output_language,
        target_language=target, status=record.status, cached=True, texts=record.texts,  # type: ignore[arg-type]
    )


@weather_risk_router.post(
    "/weather-risk/team/{workflow_id}/translations", response_model=TranslationResponse,
    dependencies=[Depends(require_demo_token)],
)
async def translate_team_texts(
    workflow_id: UUID, request: TranslationRequest, store: Store = Depends(get_store),
    settings: Settings = Depends(get_settings),
) -> TranslationResponse:
    """Agent texts of a finished workflow in another language – for display only.

    Not a workflow run: nothing is recomputed and the original texts stay unchanged. All agent
    texts are translated in one bundled call and cached in the state per target language, so
    the same language is never translated twice. The same language as the run returns
    ORIGINAL without any call.
    """
    target = request.target_language
    data = await store_call(store.get, str(workflow_id))
    state = WeatherRiskWorkflowState.model_validate(data)
    source = state.request.output_language
    if state.workflow_status == "RUNNING":
        raise api_error(409, "WORKFLOW_RUNNING")
    if target == source:
        return TranslationResponse(
            workflow_id=state.workflow_id, version=state.version, source_language=source,
            target_language=target, status="ORIGINAL",
        )
    if (cached := _cached(state, target)) is not None:
        return cached
    try:
        service_ = translation.TranslationService(translation.load_translation_settings())
    except ValueError as exc:
        logger.error("Invalid chat translation configuration: %s", exc)
        raise api_error(503, "CONFIG_INVALID") from exc
    lock = _TRANSLATION_LOCKS.setdefault((state.workflow_id, target), asyncio.Lock())
    async with lock:  # one translation per workflow and language, also for concurrent requests
        state = WeatherRiskWorkflowState.model_validate(await store_call(store.get, str(workflow_id)))
        if (cached := _cached(state, target)) is not None:
            return cached
        texts = translation.agent_texts(state, settings.max_reanalyses)
        started = time.perf_counter()
        result = await service_.translate_agent_result(texts, source, target)
        if result.status == "DISABLED":
            return TranslationResponse(
                workflow_id=state.workflow_id, version=state.version, source_language=source,
                target_language=target, status="DISABLED",
            )
        # Save the cache entry and the audit entry. A concurrent change (e.g. a decision)
        # wins: reload and add the same result again, without a second translation call.
        for _ in range(3):
            translation.record_translation(
                state, result, source, target, len(texts), translation.elapsed_ms(started),
            )
            state.version += 1
            try:
                await asyncio.to_thread(store.update, state.model_dump(mode="json"), state.version - 1)
                break
            except StoreConflict:
                state = WeatherRiskWorkflowState.model_validate(await store_call(store.get, str(workflow_id)))
            except Exception as exc:
                logger.exception("Weather-risk storage operation failed")
                raise api_error(503, "STORE_UNAVAILABLE") from exc
        else:
            raise api_error(409, "WORKFLOW_CHANGED")
    return TranslationResponse(
        workflow_id=state.workflow_id, version=state.version, source_language=source, target_language=target,
        status=result.status, texts=result.texts if result.status == "TRANSLATED" else {},
    )


@weather_risk_router.get(
    "/weather-risk/team/{workflow_id}/texts", response_model=dict[str, dict[str, str | None]],
    dependencies=[Depends(require_demo_token)],
)
async def team_texts_by_language(
    workflow_id: UUID, store: Store = Depends(get_store), settings: Settings = Depends(get_settings),
) -> dict[str, dict[str, str | None]]:
    """Agent texts per language: {"outcome.summary": {"de": "…", "en": null, "fr": "…", "ja": null}}.

    The run's language holds the original (authoritative); other languages hold a cached,
    validated translation or null.
    """
    state = WeatherRiskWorkflowState.model_validate(await store_call(store.get, str(workflow_id)))
    source = state.request.output_language
    result: dict[str, dict[str, str | None]] = {}
    for key, original in translation.agent_texts(state, settings.max_reanalyses).items():
        by_language: dict[str, str | None] = {}
        for language in ("de", "en", "fr", "ja"):
            record = state.translations.get(language)
            by_language[language] = original if language == source else (
                record.texts.get(key) if record and record.status == "TRANSLATED" else None
            )
        result[key] = by_language
    return result
