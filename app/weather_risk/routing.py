"""Programmatic routing: which agents run, which topics are analysed, is a human required?

All rules live in ``DEFAULT_RULES``. They are data, not nested if/else, and every decision is
made from structured values (levels, events), never from LLM free text.
"""

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel

from app.weather_risk.common import LEVEL_RANK, Level
from app.weather_risk.events import HazardEvent
from app.weather_risk.settings import Settings

# Agents grouped in execution stages. Agents inside a stage are independent and run in parallel.
STAGES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("analysis", ("weather_data", "weather_risk")),
    ("impact", ("insurance", "claims", "prevention")),
    ("review", ("governance",)),
    ("challenge", ("devils_advocate",)),
    ("synthesis", ("orchestrator",)),
)
ALL_AGENTS = tuple(agent for _, agents in STAGES for agent in agents)

# Asset class an analysis topic is about (documentation and validation hint for the agents).
TOPIC_ASSETS = {
    "vehicle_impact": ("VEHICLES",),
    "building_impact": ("BUILDINGS",),
    "water_damage_risk": ("BUILDINGS", "HOUSEHOLD"),
    "infrastructure_impact": ("INFRASTRUCTURE",),
    "personal_and_operational_impact": ("PERSONS", "BUSINESS"),
    "agriculture_impact": ("AGRICULTURE",),
}


@dataclass(frozen=True)
class RoutingRules:
    # Highest known weather level -> agents to run.
    agents_by_level: dict[str, tuple[str, ...]] = field(default_factory=lambda: {
        "UNKNOWN": ("weather_data",),
        "LOW": ("weather_data",),
        "MODERATE": ("weather_data", "weather_risk", "insurance", "prevention", "orchestrator"),
        "HIGH": ("weather_data", "weather_risk", "insurance", "claims", "prevention",
                 "governance", "devils_advocate", "orchestrator"),
        "SEVERE": ("weather_data", "weather_risk", "insurance", "claims", "prevention",
                   "governance", "devils_advocate", "orchestrator"),
    })
    # Event -> analysis topics. HAIL, HEAVY_RAIN etc. are mapped for future detectors.
    event_topics: dict[str, tuple[str, ...]] = field(default_factory=lambda: {
        "HAIL": ("vehicle_impact", "building_impact"),
        "HEAVY_RAIN": ("water_damage_risk", "building_impact"),
        "STORM": ("building_impact", "infrastructure_impact"),
        "THUNDERSTORM": ("building_impact", "infrastructure_impact"),
        "HEAT": ("personal_and_operational_impact",),
        "FROST": ("building_impact", "personal_and_operational_impact"),
        "SNOW": ("building_impact", "infrastructure_impact"),
        "FLOOD": ("water_damage_risk", "building_impact"),
        "DROUGHT": ("agriculture_impact",),
    })
    # Events below this level need no impact analysis.
    topic_min_level: str = "MODERATE"


DEFAULT_RULES = RoutingRules()


class TopicPlan(BaseModel):
    topic: str
    events: list[str]


class RoutingDecision(BaseModel):
    level: Level
    path: Literal["INFORMATION", "ANALYSIS", "FULL_REVIEW"]
    agents: list[str]
    skipped_agents: list[str]
    topics: list[TopicPlan]
    human_approval_required: bool
    reasons: list[str]


def plan_topics(events: list[HazardEvent], rules: RoutingRules = DEFAULT_RULES) -> list[TopicPlan]:
    """Bundle the topics of all relevant events: a shared topic is analysed once."""
    plan: dict[str, list[str]] = {}
    for event in events:
        if LEVEL_RANK[event.level] < LEVEL_RANK[rules.topic_min_level]:
            continue
        for topic in rules.event_topics.get(event.event_type, ()):
            plan.setdefault(topic, []).append(event.event_type)
    return [TopicPlan(topic=topic, events=names) for topic, names in plan.items()]


def decide_route(
    level: Level, events: list[HazardEvent], settings: Settings, rules: RoutingRules = DEFAULT_RULES
) -> RoutingDecision:
    agents = list(rules.agents_by_level[level])
    reasons = [f"Höchste bewertbare Wetterstufe: {level}"]
    if settings.automation_level == 0:
        agents = [name for name in agents if name == "weather_data"]
        reasons.append("Automatisierungsstufe 0: nur Information")
    elif settings.automation_level == 1:
        agents = [name for name in agents if name != "prevention"]
        reasons.append("Automatisierungsstufe 1: Analyse ohne Massnahmenvorschläge")
    topics = plan_topics(events, rules) if "insurance" in agents else []
    if topics:
        reasons.append("Analysethemen: " + ", ".join(plan.topic for plan in topics))
    approval = settings.automation_level >= 2 and (
        level == "SEVERE"
        or (
            settings.recommendations_affect_customers and "prevention" in agents
            and LEVEL_RANK[level] >= LEVEL_RANK[settings.human_approval_min_level]
        )
    )
    if approval:
        reasons.append("Menschliche Freigabe erforderlich (Eskalationsregel)")
    path = "INFORMATION" if agents == ["weather_data"] else (
        "FULL_REVIEW" if "governance" in agents else "ANALYSIS"
    )
    return RoutingDecision(
        level=level, path=path, agents=agents,
        skipped_agents=[name for name in ALL_AGENTS if name not in agents],
        topics=topics, human_approval_required=approval, reasons=reasons,
    )
