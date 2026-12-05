"""Structured, validated outputs of the AI agents.

Agents only *return* these objects. The workflow validates them (schema first, then the
semantic checks in ``gates``) before any later step may use them, and only the workflow
writes them into the workflow state.
"""

import re
from typing import ClassVar, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.weather_risk.common import Confidence, EventType, Level, Topic

# Heuristic guards in all output languages (de, en, fr, ja): agents must not invent costs,
# claim counts or probabilities, and modelled or simulated data is not a measurement.
# Codes (levels, verdicts …) are checked by the schema itself (Literal types), so they must
# match exactly whatever language the free text is written in.
_INVENTED_NUMBERS = re.compile(
    r"\d[\d'’.,\s]*\s*(?:%|％|prozent|percent|pour\s*cent|パーセント|chf|franken|francs?|fr\.|eur|euros?|€|円)"
    r"|(?:chf|fr\.|€)\s*\d"
    r"|\d+\s+(?:schäden|schadenfälle|schadenmeldungen|schadensfälle|claims|damage\s+claims|sinistres|dommages)"
    r"|\d+\s*件の?(?:損害|請求|事故)",
    re.IGNORECASE,
)
_MEASURED = re.compile(
    r"\bgemessen\w*\s+(?:wetter)?(?:daten|werte)\b|\bmeasured\s+(?:weather\s+)?(?:data|values)\b"
    r"|\b(?:données|valeurs)\s+(?:météo(?:rologiques)?\s+)?mesurées\b|実測(?:値|データ)",
    re.IGNORECASE,
)
_NEGATION = re.compile(r"\b(?:kein\w*|nicht|ohne|no|not|without|non|pas|sans|aucune?s?)\b", re.IGNORECASE)
_NEGATION_AFTER = re.compile(r"\s*(?:では|じゃ)?(?:ありません|ない|なく)")


def _strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, BaseModel):
        return _strings(value.model_dump())
    if isinstance(value, dict):
        return [text for item in value.values() for text in _strings(item)]
    if isinstance(value, (list, tuple)):
        return [text for item in value for text in _strings(item)]
    return []


class AgentOutput(BaseModel):
    """Common base: a short reasoning summary plus explicit unknowns."""

    # Text fields that may legitimately be empty (they are still length-checked).
    OPTIONAL_TEXT_FIELDS: ClassVar[set[str]] = set()

    summary: str = Field(min_length=1, max_length=1500)
    unknowns: list[str] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def reject_blank_and_invented_content(self):
        for text in _strings(self.model_dump(exclude=self.OPTIONAL_TEXT_FIELDS)):
            if not text.strip():
                raise ValueError("Empty text is not allowed")
            if len(text) > 1500:
                raise ValueError("Text too long")
            if _INVENTED_NUMBERS.search(text):
                raise ValueError("Costs, percentages or claim counts must not be invented")
            for match in _MEASURED.finditer(text):
                before = text[max(0, match.start() - 40):match.start()]
                after = text[match.end():match.end() + 12]  # Japanese negates after the noun
                if not _NEGATION.search(before) and not _NEGATION_AFTER.match(after):
                    raise ValueError("Modelled or simulated weather must not be called measured")
        return self


class WeatherAnalysisResult(AgentOutput):
    """Weather Data Analyst."""

    data_status: Literal["SUFFICIENT", "PARTIAL", "UNKNOWN"]
    relevant_parameters: list[str] = Field(max_length=8)
    notable_conditions: list[str] = Field(max_length=6)


class EventAssessment(BaseModel):
    event_type: EventType
    risk_level: Level  # must repeat the rule-based level computed by the workflow
    confidence: Confidence
    evidence: list[str] = Field(max_length=6)
    reasoning_summary: str = Field(min_length=1, max_length=600)
    unknowns: list[str] = Field(max_length=6)
    requires_escalation: bool


class WeatherRiskResult(AgentOutput):
    """Severe Weather Risk Agent: explains the rule-based assessment, never replaces it."""

    OPTIONAL_TEXT_FIELDS: ClassVar[set[str]] = {"ml_label_reported"}

    location: str = Field(min_length=1, max_length=200)
    time_period: str = Field(min_length=1, max_length=200)
    assessments: list[EventAssessment] = Field(min_length=1, max_length=6)
    # Label of an ML prediction as reported by the agent; "" if there is none.
    ml_label_reported: str = Field(default="", max_length=60)


class ImpactItem(BaseModel):
    topic: Topic
    asset_class: Literal[
        "BUILDINGS", "VEHICLES", "HOUSEHOLD", "AGRICULTURE", "BUSINESS", "INFRASTRUCTURE", "PERSONS"
    ]
    description: str = Field(min_length=1, max_length=500)
    possible_relevance: Literal["POSSIBLE", "UNKNOWN"]
    statement_kind: Literal["INFERENCE", "ASSUMPTION"]


class InsuranceImpactResult(AgentOutput):
    """Insurance Impact Agent: hypotheses about relevance, no loss prediction."""

    impacts: list[ImpactItem] = Field(min_length=1, max_length=12)


class ClaimsImpactResult(AgentOutput):
    """Claims Impact Agent."""

    claims_relevance: Literal["LOW", "MODERATE", "HIGH", "UNKNOWN"]
    # Only UNKNOWN is accepted: there is no operational claims data in this prototype.
    claims_volume: Literal["UNKNOWN"]
    claim_categories: list[str] = Field(max_length=8)
    preparation_areas: list[str] = Field(max_length=8)
    required_information: list[str] = Field(min_length=1, max_length=8)


class Measure(BaseModel):
    category: Literal[
        "WEATHER_INFORMATION", "GENERAL_PREVENTION", "CUSTOMER_SERVICE_PREPARATION",
        "CLAIMS_PREPARATION", "INTERNAL_ORGANISATION",
    ]
    description: str = Field(min_length=1, max_length=500)


class PreventionResult(AgentOutput):
    """Prevention & Customer Support Agent. Proposals only; nothing is sent or executed."""

    measures: list[Measure] = Field(min_length=1, max_length=8)


class GovernanceFinding(BaseModel):
    area: Literal[
        "DATA_QUALITY", "TIMELINESS", "DATA_SOURCE", "UNCERTAINTY", "PRIVACY", "FALSE_ALARM",
        "MISINTERPRETATION", "AUTOMATED_DECISION", "TRACEABILITY", "AUDITABILITY",
        "HUMAN_OVERSIGHT",
    ]
    severity: Literal["INFO", "WARNING", "BLOCKING"]
    description: str = Field(min_length=1, max_length=500)


class GovernanceResult(AgentOutput):
    """Risk & Governance Agent."""

    findings: list[GovernanceFinding] = Field(min_length=1, max_length=12)
    human_oversight_required: bool


class DevilsAdvocateResult(AgentOutput):
    """Devil's Advocate."""

    verdict: Literal["ACTION_JUSTIFIED", "MONITOR_SITUATION", "MORE_DATA_REQUIRED", "NO_ACTION_REQUIRED"]
    data_sufficient: bool
    risk_justified: bool
    risk_possibly_overstated: bool
    contradictions: list[str] = Field(max_length=6)
    challenges: list[str] = Field(min_length=1, max_length=8)


class OrchestratorResult(AgentOutput):
    """Weather Orchestrator: technical control stays in code; this is only the synthesis."""

    analysis_goal: str = Field(min_length=1, max_length=300)
    region_context: str = Field(min_length=1, max_length=500)
    contradictions: list[str] = Field(max_length=6)
    uncertainties: list[str] = Field(min_length=1, max_length=8)

    @field_validator("analysis_goal")
    @classmethod
    def goal_is_text(cls, value: str) -> str:
        return value.strip()


# Which output schema each agent must produce.
AGENT_SCHEMAS: dict[str, type[AgentOutput]] = {
    "weather_data": WeatherAnalysisResult,
    "weather_risk": WeatherRiskResult,
    "insurance": InsuranceImpactResult,
    "claims": ClaimsImpactResult,
    "prevention": PreventionResult,
    "governance": GovernanceResult,
    "devils_advocate": DevilsAdvocateResult,
    "orchestrator": OrchestratorResult,
}
