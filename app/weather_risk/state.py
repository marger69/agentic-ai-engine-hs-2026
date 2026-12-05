"""WeatherRiskWorkflowState: the single, persisted record of one analysis.

Only workflow code writes to it. Agents return structured outputs; the workflow validates
them and stores them in the matching field (``AGENT_FIELDS``).
"""

from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from app.weather_risk import workflow
from app.weather_risk.common import DISCLAIMER, Confidence, Level, StatementKind
from app.weather_risk.events import HazardEvent
from app.weather_risk.gates import DataQuality, GateResult
from app.weather_risk.ml import MLPrediction
from app.weather_risk.outputs import (
    ClaimsImpactResult, DevilsAdvocateResult, GovernanceResult, InsuranceImpactResult,
    OrchestratorResult, PreventionResult, WeatherAnalysisResult, WeatherRiskResult,
)
from app.weather_risk.provider import Forecast, ForecastSummary
from app.weather_risk.routing import RoutingDecision

WORKFLOW_VERSION = "2.0"
AGENT_VERSION = "1"

WorkflowStatus = Literal[
    "RUNNING", "COMPLETED", "INSUFFICIENT_DATA", "FAILED", "WAITING_FOR_HUMAN_APPROVAL",
    "APPROVED", "REJECTED", "REANALYSIS_REQUESTED",
]
NodeStatus = Literal["PENDING", "RUNNING", "COMPLETED", "WAITING", "SKIPPED", "FAILED"]
ErrorKind = Literal[
    "INVALID_INPUT", "PROVIDER_UNAVAILABLE", "PLACE_NOT_RESOLVED", "INVALID_WEATHER_DATA",
    "LLM_UNAVAILABLE", "AGENT_TIMEOUT", "INVALID_AGENT_OUTPUT", "ML_MODEL_FAILURE",
    "WORKFLOW_TIMEOUT", "INTERNAL_ERROR",
]

# (node name, label, kind) in execution order. The order is the documented workflow.
WORKFLOW_NODES: tuple[tuple[str, str, str], ...] = (
    ("input_validation", "Eingabe validieren", "CODE"),
    ("fetch_weather", "Wetterdaten abrufen", "CODE"),
    ("data_quality_gate", "Datenqualität prüfen", "GATE"),
    ("ml_assessment", "ML-Modell (optional)", "CODE"),
    ("risk_assessment", "Regelbasierte Risikobewertung", "CODE"),
    ("risk_router", "Programmatisches Routing", "CODE"),
    ("weather_analysis", "Weather Data Analyst", "AGENT"),
    ("weather_risk_agent", "Severe Weather Risk Agent", "AGENT"),
    ("risk_quality_gate", "Risiko-Qualitätsprüfung", "GATE"),
    ("insurance_impact", "Insurance Impact Agent", "AGENT"),
    ("claims_impact", "Claims Impact Agent", "AGENT"),
    ("prevention", "Prevention & Customer Support Agent", "AGENT"),
    ("fan_in", "Fan-in / Aggregation", "CODE"),
    ("governance_review", "Risk & Governance Agent", "AGENT"),
    ("devils_advocate", "Devil's Advocate", "AGENT"),
    ("governance_gate", "Governance-Gate", "GATE"),
    ("orchestrator_summary", "Weather Orchestrator", "AGENT"),
    ("quality_gate", "Abschluss-Qualitätsprüfung", "GATE"),
    ("human_gate", "Menschliche Freigabe", "HUMAN"),
)
AGENT_NODES = {
    "weather_data": "weather_analysis", "weather_risk": "weather_risk_agent",
    "insurance": "insurance_impact", "claims": "claims_impact", "prevention": "prevention",
    "governance": "governance_review", "devils_advocate": "devils_advocate",
    "orchestrator": "orchestrator_summary",
}
# Agent -> state field its validated output is written to.
AGENT_FIELDS = {
    "weather_data": "weather_analysis", "weather_risk": "weather_risk_assessment",
    "insurance": "insurance_impacts", "claims": "claims_impacts",
    "prevention": "prevention_recommendations", "governance": "governance_findings",
    "devils_advocate": "devil_advocate_findings", "orchestrator": "final_summary",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Statement(BaseModel):
    kind: StatementKind
    text: str
    source: str = ""


class Coordinates(BaseModel):
    latitude: float
    longitude: float
    elevation_m: float | None = None


# Language of the free-text fields the agents write (summary, evidence, unknowns …).
# Codes (levels, statuses, verdicts …) stay English in every language.
OutputLanguage = Literal["de", "en", "fr", "ja"]


class LocationRef(BaseModel):
    """A place chosen in the chat's place search (chip): name, region and coordinates."""

    name: str = Field(min_length=1, max_length=100)
    admin1: str | None = Field(default=None, max_length=100)
    country: str = Field(pattern=r"^[A-Z]{2}$")
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    timezone: str | None = Field(default=None, max_length=60)


class RequestInfo(BaseModel):
    place: str
    question: str = ""
    provider: Literal["mcp", "simulated"] = "mcp"
    scenario: str = "calm"
    output_language: OutputLanguage = "de"
    # Set when the place was chosen from the place search: its coordinates resolve
    # ambiguous Swiss place names (e.g. two places called "Wil").
    location: LocationRef | None = None


class NodeRecord(BaseModel):
    name: str
    label: str
    kind: Literal["CODE", "AGENT", "GATE", "HUMAN"]
    status: NodeStatus = "PENDING"
    started_at: str | None = None
    ended_at: str | None = None
    duration_ms: int | None = None
    attempts: int = 0
    detail: str = ""


class WorkflowError(BaseModel):
    kind: ErrorKind
    node: str
    message: str


class AuditEvent(BaseModel):
    time: str = Field(default_factory=now_iso)
    category: Literal[
        "SYSTEM", "DATA_SOURCE", "NODE", "ROUTING", "GATE", "AGENT_RESULT", "RETRY", "ERROR", "HUMAN",
        "TRANSLATION",
    ]
    action: str
    detail: str


class HumanDecision(BaseModel):
    action: Literal["APPROVE", "REJECT", "REQUEST_REANALYSIS"]
    time: str = Field(default_factory=now_iso)
    # Neither a token nor a login identifies a person in this demo; no person is recorded.
    note: str = "keine Identität erfasst"
    # Optional free text of the decision (no identity; e-mail addresses are rejected by the API).
    # It is never translated; ui_language records the UI language at the time of the decision.
    comment: str = ""
    ui_language: OutputLanguage | None = None


class TranslationRecord(BaseModel):
    """A display translation of the agent texts of one workflow into one language.

    Only a display aid: the original agent texts in the state stay authoritative and are
    never changed. Codes, routing, gates and the decision are not touched by a translation.
    """

    source_language: OutputLanguage
    target_language: OutputLanguage
    time: str = Field(default_factory=now_iso)
    model: str = ""
    status: Literal["TRANSLATED", "REJECTED"]
    # key (e.g. "step.prevention.evidence.0", "outcome.summary") -> translated text; empty if rejected
    texts: dict[str, str] = Field(default_factory=dict)
    # codes of failed checks of a rejected translation, e.g. NUMBERS_CHANGED
    problems: list[str] = Field(default_factory=list)


class WeatherRiskWorkflowState(BaseModel):
    workflow_id: str = Field(default_factory=lambda: str(uuid4()))
    version: int = 1
    workflow_version: str = WORKFLOW_VERSION
    workflow_status: WorkflowStatus = "RUNNING"
    disclaimer: str = DISCLAIMER
    request: RequestInfo
    automation_level: int = 2

    location: str | None = None
    coordinates: Coordinates | None = None
    analysis_timestamp: str = Field(default_factory=now_iso)
    finished_at: str | None = None
    duration_ms: int | None = None
    llm_model: str = ""
    llm_calls: int = 0

    simulated: bool = False
    data_origin: Literal["REAL", "SIMULATED", "UNKNOWN"] = "UNKNOWN"
    weather_data_source: str | None = None
    weather_data: workflow.Weather | None = None
    forecast: Forecast | None = None
    forecast_summary: ForecastSummary | None = None
    weather_data_quality: DataQuality | None = None
    ml_prediction: MLPrediction | None = None

    detected_weather_risks: list[HazardEvent] = Field(default_factory=list)
    unassessed_events: list[str] = Field(default_factory=list)
    severe_weather_risk_level: Level = "UNKNOWN"
    # Separate concept: no insurance exposure or claims data exists, so it stays UNKNOWN.
    insurance_risk: Literal["UNKNOWN"] = "UNKNOWN"
    confidence: Confidence = "UNKNOWN"
    routing: RoutingDecision | None = None

    weather_analysis: WeatherAnalysisResult | None = None
    weather_risk_assessment: WeatherRiskResult | None = None
    insurance_impacts: InsuranceImpactResult | None = None
    claims_impacts: ClaimsImpactResult | None = None
    prevention_recommendations: PreventionResult | None = None
    governance_findings: GovernanceResult | None = None
    devil_advocate_findings: DevilsAdvocateResult | None = None
    final_summary: OrchestratorResult | None = None
    final_summary_source: Literal["AGENT", "CODE_FALLBACK", "NONE"] = "NONE"

    facts: list[Statement] = Field(default_factory=list)
    assumptions: list[Statement] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[WorkflowError] = Field(default_factory=list)

    human_approval_required: bool = False
    human_decisions: list[HumanDecision] = Field(default_factory=list)
    # Cache of display translations of the agent texts, per target language (see translation.py).
    translations: dict[str, TranslationRecord] = Field(default_factory=dict)
    # Set once a requested reanalysis was started: it can be started only once.
    successor_workflow_id: str | None = None
    # Set on a reanalysis: the workflow it replaces and how many reanalyses precede it.
    previous_workflow_id: str | None = None
    reanalysis_round: int = 0

    gates: list[GateResult] = Field(default_factory=list)
    nodes: list[NodeRecord] = Field(
        default_factory=lambda: [NodeRecord(name=n, label=label, kind=kind) for n, label, kind in WORKFLOW_NODES]  # type: ignore[arg-type]
    )
    audit: list[AuditEvent] = Field(default_factory=list)

    def node(self, name: str) -> NodeRecord:
        return next(item for item in self.nodes if item.name == name)

    def record(self, category: str, action: str, detail: str) -> None:
        self.audit.append(AuditEvent(category=category, action=action, detail=detail))  # type: ignore[arg-type]

    def fail(self, kind: str, node: str, message: str) -> None:
        self.errors.append(WorkflowError(kind=kind, node=node, message=message))  # type: ignore[arg-type]
        self.record("ERROR", node, f"{kind}: {message}")
