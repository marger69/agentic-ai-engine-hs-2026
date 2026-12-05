"""HTTP interface for the weather risk demonstrator."""

import asyncio
import hmac
import logging
import os
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field, field_validator

from app.weather_risk import service, team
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
    provider = {"real": "mcp", "simulated": "simulated"}.get(request.data_source or "", settings.weather_provider)
    info = RequestInfo(
        place=request.place, question=request.question.strip(), provider=provider,  # type: ignore[arg-type]
        scenario=request.scenario,
    )
    return await run_team(info, store, settings)


@weather_risk_router.get(
    "/weather-risk/team/{workflow_id}", response_model=WeatherRiskWorkflowState,
    dependencies=[Depends(require_demo_token)],
)
async def get_team_analysis(workflow_id: UUID, store: Store = Depends(get_store)) -> WeatherRiskWorkflowState:
    data = await store_call(store.get, str(workflow_id))
    return WeatherRiskWorkflowState.model_validate(data)


class ApprovalRequest(BaseModel):
    action: Literal["APPROVE", "REJECT", "REQUEST_REANALYSIS"]
    expected_version: int = Field(ge=1)


@weather_risk_router.post(
    "/weather-risk/team/{workflow_id}/approval", response_model=WeatherRiskWorkflowState,
    dependencies=[Depends(require_demo_token)],
)
async def approve_team_analysis(
    workflow_id: UUID, request: ApprovalRequest, store: Store = Depends(get_store)
) -> WeatherRiskWorkflowState:
    data = await store_call(store.get, str(workflow_id))
    state = WeatherRiskWorkflowState.model_validate(data)
    if state.version != request.expected_version or state.workflow_status != "WAITING_FOR_HUMAN_APPROVAL":
        raise HTTPException(status_code=409, detail="Workflow ist nicht in dieser Version freigabefaehig.")
    team.apply_human_decision(state, request.action)
    await store_call(store.update, state.model_dump(mode="json"), request.expected_version)
    return state


@weather_risk_router.post(
    "/weather-risk/team/{workflow_id}/reanalysis", response_model=WeatherRiskWorkflowState,
    dependencies=[Depends(require_demo_token)],
)
async def reanalyze_team(
    workflow_id: UUID, store: Store = Depends(get_store), settings: Settings = Depends(get_settings),
) -> WeatherRiskWorkflowState:
    data = await store_call(store.get, str(workflow_id))
    previous = WeatherRiskWorkflowState.model_validate(data)
    if previous.workflow_status != "REANALYSIS_REQUESTED" or previous.successor_workflow_id:
        raise HTTPException(status_code=409, detail="Keine erneute Analyse angefordert oder bereits gestartet.")
    successor = team.create_state(previous.request, settings)
    # Claim the request atomically first: a concurrent second start fails with 409.
    previous.successor_workflow_id = successor.workflow_id
    previous.record("HUMAN", "reanalysis:started", f"Nachfolger={successor.workflow_id}")
    previous.version += 1
    await store_call(store.update, previous.model_dump(mode="json"), previous.version - 1)
    return await run_team(previous.request, store, settings, str(workflow_id), state=successor)
