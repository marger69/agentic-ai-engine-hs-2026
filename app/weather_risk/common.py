"""Shared vocabulary of the Weather Risk Intelligence team."""

from typing import Literal

# Severity of a *weather* event. This is never an insurance loss estimate.
Level = Literal["LOW", "MODERATE", "HIGH", "SEVERE", "UNKNOWN"]
Confidence = Literal["LOW", "MEDIUM", "HIGH", "UNKNOWN"]
# Epistemic status of a statement shown to the user.
StatementKind = Literal["FACT", "ASSUMPTION", "INFERENCE", "UNKNOWN", "SIMULATED"]

LEVEL_RANK = {"UNKNOWN": -1, "LOW": 0, "MODERATE": 1, "HIGH": 2, "SEVERE": 3}
CONFIDENCE_RANK = {"UNKNOWN": 0, "LOW": 1, "MEDIUM": 2, "HIGH": 3}

EventType = Literal[
    "HEAT", "FROST", "STORM", "HEAVY_RAIN", "HAIL", "THUNDERSTORM", "SNOW", "FLOOD", "DROUGHT"
]
# Events for which this prototype has a rule. All other events stay UNKNOWN.
EVALUATED_EVENTS: tuple[str, ...] = ("HEAT", "FROST", "STORM")
UNEVALUATED_EVENTS: tuple[str, ...] = (
    "HEAVY_RAIN", "HAIL", "THUNDERSTORM", "SNOW", "FLOOD", "DROUGHT",
)

# Analysis topics an event can require (see routing.DEFAULT_RULES).
Topic = Literal[
    "vehicle_impact", "building_impact", "water_damage_risk", "infrastructure_impact",
    "personal_and_operational_impact", "agriculture_impact",
]

DISCLAIMER = (
    "Nicht produktiver Demonstrator. Modellierte oder simulierte Wetterdaten und ungeprüfte "
    "KI-Texte; keine offizielle Warnung und keine Grundlage für Versicherungsentscheidungen. "
    "Die Hitze-, Frost- und aktuellen Windregeln sind illustrativ."
)

# Human-readable agent names shown in documentation and dashboard.
AGENT_LABELS = {
    "weather_data": "Weather Data Analyst",
    "weather_risk": "Severe Weather Risk Agent",
    "insurance": "Insurance Impact Agent",
    "claims": "Claims Impact Agent",
    "prevention": "Prevention & Customer Support Agent",
    "governance": "Risk & Governance Agent",
    "devils_advocate": "Devil's Advocate",
    "orchestrator": "Weather Orchestrator",
}


def max_level(levels: list[str]) -> Level:
    """Highest known level; UNKNOWN only if nothing is assessable."""
    known = [level for level in levels if level != "UNKNOWN"]
    return max(known, key=LEVEL_RANK.__getitem__) if known else "UNKNOWN"  # type: ignore[return-value]
