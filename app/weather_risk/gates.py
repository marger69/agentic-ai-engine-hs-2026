"""Quality gates and semantic checks between workflow steps (all deterministic code).

A gate returns PASS, FAIL (stop), RETRY (try again) or HUMAN_REVIEW (a person must look).
Agent outputs that pass the schema are additionally checked against the rule-based facts:
an agent can explain or escalate, but never overwrite what the code has determined.
"""

from typing import Literal

from pydantic import BaseModel

from app.weather_risk import workflow
from app.weather_risk.common import CONFIDENCE_RANK, LEVEL_RANK, Confidence, Level
from app.weather_risk.events import HazardEvent
from app.weather_risk.outputs import (
    ClaimsImpactResult, DevilsAdvocateResult, GovernanceResult, InsuranceImpactResult,
    WeatherAnalysisResult, WeatherRiskResult,
)
from app.weather_risk.provider import Forecast
from app.weather_risk.routing import TOPIC_ASSETS, TopicPlan

GateDecision = Literal["PASS", "FAIL", "RETRY", "HUMAN_REVIEW"]


class OutputRejected(ValueError):
    """An agent output is schema-valid but contradicts the rule-based results."""


class GateResult(BaseModel):
    gate: str
    decision: GateDecision
    reasons: list[str]


class QualityCheck(BaseModel):
    name: str
    passed: bool
    detail: str


class DataQuality(BaseModel):
    status: Literal["GOOD", "PARTIAL", "INSUFFICIENT"]
    checks: list[QualityCheck]


def assess_data_quality(
    weather: workflow.Weather | None, forecast: Forecast | None, problems: dict[str, str]
) -> DataQuality:
    """Summarise what is known about data quality. ``problems`` holds validation failures."""
    checks = [
        QualityCheck(
            name="current_weather", passed=weather is not None and "current" not in problems,
            detail=problems.get("current", "Aktuelle Werte, Einheiten und Zeitstempel geprüft"),
        ),
        QualityCheck(
            name="forecast_24h", passed=forecast is not None,
            detail=problems.get("forecast", "24 zusammenhängende UTC-Stunden mit Einheiten geprüft"),
        ),
    ]
    complete = forecast is not None and all(
        value is not None
        for series in (forecast.hourly.temperature_2m, forecast.hourly.precipitation, forecast.hourly.wind_gusts_10m)
        for value in series
    )
    checks.append(QualityCheck(
        name="forecast_values_complete", passed=complete,
        detail="Alle Stundenwerte vorhanden" if complete else "Fehlende Prognosewerte",
    ))
    elevation = weather is not None and weather.location.elevation_m is not None
    checks.append(QualityCheck(
        name="elevation_known", passed=elevation,
        detail="Ortshöhe vorhanden" if elevation else "Ortshöhe fehlt: Böenregel nicht anwendbar",
    ))
    if weather is None or "current" in problems:
        status = "INSUFFICIENT"
    else:
        status = "GOOD" if all(check.passed for check in checks) else "PARTIAL"
    return DataQuality(status=status, checks=checks)


def confidence_cap(quality: DataQuality, simulated: bool) -> Confidence:
    """Upper bound for every confidence value in the run. Modelled data never reaches HIGH."""
    if quality.status == "INSUFFICIENT":
        return "UNKNOWN"
    cap: Confidence = "MEDIUM" if quality.status == "GOOD" else "LOW"
    return "LOW" if simulated else cap


def data_quality_gate(quality: DataQuality, origin_consistent: bool) -> GateResult:
    if not origin_consistent:
        return GateResult(
            gate="data_quality_gate", decision="FAIL",
            reasons=["Datenherkunft (echt/simuliert) widerspricht der Kennzeichnung der Daten"],
        )
    if quality.status == "INSUFFICIENT":
        return GateResult(
            gate="data_quality_gate", decision="FAIL",
            reasons=[check.detail for check in quality.checks if not check.passed],
        )
    reasons = [check.detail for check in quality.checks if not check.passed]
    return GateResult(gate="data_quality_gate", decision="PASS", reasons=reasons or ["Alle Prüfungen bestanden"])


def check_weather_analysis(output: WeatherAnalysisResult, quality: DataQuality) -> None:
    allowed = {"GOOD": "SUFFICIENT", "PARTIAL": "PARTIAL", "INSUFFICIENT": "UNKNOWN"}[quality.status]
    rank = {"UNKNOWN": 0, "PARTIAL": 1, "SUFFICIENT": 2}
    if rank[output.data_status] > rank[allowed]:
        raise OutputRejected(f"data_status {output.data_status} is better than the checked data quality")


def check_risk_result(
    output: WeatherRiskResult, events: list[HazardEvent], cap: Confidence, ml_label: str | None
) -> None:
    expected = {event.event_type: event.level for event in events if event.level != "UNKNOWN"}
    reported = [item.event_type for item in output.assessments]
    if sorted(reported) != sorted(expected):
        raise OutputRejected("Assessed events differ from the rule-based events")
    for item in output.assessments:
        if item.risk_level != expected[item.event_type]:
            raise OutputRejected(f"{item.event_type}: risk level differs from the rule-based level")
        if CONFIDENCE_RANK[item.confidence] > CONFIDENCE_RANK[cap]:
            raise OutputRejected(f"{item.event_type}: confidence exceeds the data quality limit")
        if LEVEL_RANK[item.risk_level] >= LEVEL_RANK["HIGH"] and not item.requires_escalation:
            raise OutputRejected(f"{item.event_type}: HIGH/SEVERE must require escalation")
    if output.ml_label_reported not in ("", ml_label or ""):
        raise OutputRejected("The ML prediction was reported differently than the model returned it")
    if ml_label is None and output.ml_label_reported:
        raise OutputRejected("An ML label was reported but no ML model ran")


def check_insurance_result(output: InsuranceImpactResult, topics: list[TopicPlan]) -> None:
    planned = {plan.topic for plan in topics}
    used = {item.topic for item in output.impacts}
    if not used <= planned:
        raise OutputRejected("Impact topics outside the planned analysis")
    if planned - used:
        raise OutputRejected("Planned impact topics are missing: " + ", ".join(sorted(planned - used)))
    for item in output.impacts:
        if item.asset_class not in TOPIC_ASSETS[item.topic]:
            raise OutputRejected(f"Asset class {item.asset_class} does not belong to {item.topic}")


def check_claims_result(output: ClaimsImpactResult, level: Level) -> None:
    if output.claims_relevance != "UNKNOWN" and LEVEL_RANK[output.claims_relevance] > LEVEL_RANK[level]:
        raise OutputRejected("Claims relevance exceeds the weather risk level")


def devils_advocate_conflicts(result: DevilsAdvocateResult, level: Level) -> list[str]:
    conflicts = []
    if result.verdict == "NO_ACTION_REQUIRED" and LEVEL_RANK[level] >= LEVEL_RANK["HIGH"]:
        conflicts.append(f"Gegenprüfung sieht keinen Handlungsbedarf bei Wetterstufe {level}")
    if result.verdict == "ACTION_JUSTIFIED" and not result.data_sufficient:
        conflicts.append("Gegenprüfung hält Massnahmen für gerechtfertigt, aber die Daten für unzureichend")
    conflicts.extend(result.contradictions)
    return conflicts


def governance_gate(governance: GovernanceResult, devils: DevilsAdvocateResult, level: Level) -> GateResult:
    """Escalate-only: AI findings can add a human review but never remove one."""
    reasons = [
        f"Blockierender Governance-Befund ({finding.area}): {finding.description}"
        for finding in governance.findings if finding.severity == "BLOCKING"
    ]
    if not governance.human_oversight_required and level == "SEVERE":
        reasons.append("Governance verneint menschliche Aufsicht bei Stufe SEVERE")
    reasons.extend(devils_advocate_conflicts(devils, level))
    return GateResult(
        gate="governance_gate", decision="HUMAN_REVIEW" if reasons else "PASS",
        reasons=reasons or ["Keine blockierenden Befunde oder Widersprüche"],
    )


def final_quality_gate(planned: list[str], produced: set[str], fallbacks: set[str]) -> GateResult:
    missing = [name for name in planned if name not in produced and name not in fallbacks]
    if missing:
        return GateResult(gate="quality_gate", decision="FAIL", reasons=["Fehlende Ergebnisse: " + ", ".join(missing)])
    reasons = ["Alle vorgesehenen strukturierten Ergebnisse liegen validiert vor"]
    if fallbacks:
        reasons.append("Fallback verwendet für: " + ", ".join(sorted(fallbacks)))
    return GateResult(gate="quality_gate", decision="PASS", reasons=reasons)
