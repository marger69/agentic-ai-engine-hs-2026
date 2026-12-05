"""Chat view of the programmatic workflow: validated events derived from the workflow state.

The chat only *shows* the workflow. Nothing here decides what happens next: every event is
built from the ``WeatherRiskWorkflowState`` that the workflow code (``team.Engine``) writes.
Agent content comes only from state fields, and only validated agent output reaches those
fields (``Engine.store``). Each event is a Pydantic model; an event that fails validation is
dropped, not sent. Texts are shortened and contain no stack traces, secrets or
chain-of-thought (agents return a short reasoning *summary* only).
"""

import logging
from typing import Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.weather_risk.common import StatementKind
from app.weather_risk.routing import STAGES
from app.weather_risk.state import (
    AGENT_FIELDS, AGENT_NODES, ErrorKind, NodeRecord, NodeStatus, WeatherRiskWorkflowState,
    WorkflowStatus, now_iso,
)

logger = logging.getLogger(__name__)

EventName = Literal[
    "WORKFLOW_STARTED", "STEP_STATUS_CHANGED", "ROUTING_DECISION", "WORKFLOW_FINISHED", "STREAM_ERROR",
]
StepType = Literal["CODE", "AI AGENT", "ML", "HUMAN"]

# Display names in the chat: AI agents end in "KI-Agent"; steps the program code executes are
# marked "(Code)", so the difference between code and AI stays visible.
STEP_NAMES = {
    "input_validation": "Eingabe prüfen (Code)",
    "fetch_weather": "Wetterdaten laden (Code)",
    "data_quality_gate": "Datenqualität prüfen (Code)",
    "ml_assessment": "ML-Risikomodell, optional (Code)",
    "risk_assessment": "Regelbasierte Risikobewertung (Code)",
    "risk_router": "Routing-Entscheidung (Code)",
    "weather_analysis": "Weather Data Analyst KI-Agent",
    "weather_risk_agent": "Severe Weather Risk KI-Agent",
    "risk_quality_gate": "Risiko-Qualitätsprüfung (Code)",
    "insurance_impact": "Insurance Impact KI-Agent",
    "claims_impact": "Claims Impact KI-Agent",
    "prevention": "Prevention & Customer Support KI-Agent",
    "fan_in": "Ergebnisse zusammenführen (Code)",
    "governance_review": "Risk & Governance KI-Agent",
    "devils_advocate": "Devil's Advocate KI-Agent",
    "governance_gate": "Governance-Gate (Code)",
    "orchestrator_summary": "Weather Orchestrator KI-Agent (Zusammenfassung)",
    "quality_gate": "Abschluss-Qualitätsprüfung (Code)",
    "human_gate": "Human-Freigabe",
}
DECISION_LABELS = {"APPROVE": "Freigegeben", "REJECT": "Abgelehnt", "REQUEST_REANALYSIS": "Neu analysieren"}
NODE_AGENT = {node: agent for agent, node in AGENT_NODES.items()}
# Agents of one stage run in parallel (asyncio.gather in team.run_stage).
PARALLEL_GROUPS = {
    AGENT_NODES[agent]: stage for stage, agents in STAGES if len(agents) > 1 for agent in agents
}
PATH_LABELS = {"INFORMATION": "Informationspfad", "ANALYSIS": "Analysepfad", "FULL_REVIEW": "Vollprüfung"}
# What happens when a step fails (mirrors team.OPTIONAL_AGENTS and the ML step).
FALLBACKS = {
    "weather_analysis": "Fallback: Workflow läuft ohne Weather Data Analyst KI-Agent weiter",
    "orchestrator_summary": "Fallback: Zusammenfassung wird vom Programmcode erstellt",
    "ml_assessment": "Fallback: Workflow läuft ohne ML-Ergebnis weiter",
}
NO_FALLBACK = "Kein Fallback: Workflow wird kontrolliert beendet"
# Fixed, user-facing texts per error category: raw exception text is never shown.
ERROR_TEXTS = {
    "INVALID_INPUT": "Ungültige Eingabe.",
    "PROVIDER_UNAVAILABLE": "Wetterquelle nicht erreichbar oder Prognose nicht verfügbar.",
    "PLACE_NOT_RESOLVED": "Ort konnte nicht aufgelöst werden.",
    "INVALID_WEATHER_DATA": "Wetterdaten ungültig, unvollständig oder nicht aktuell.",
    "LLM_UNAVAILABLE": "Sprachmodell nicht erreichbar.",
    "AGENT_TIMEOUT": "Zeitlimit des Agents überschritten.",
    "INVALID_AGENT_OUTPUT": "Agent-Ausgabe hat die Schema- oder Regelprüfung nicht bestanden und wurde verworfen.",
    "ML_MODEL_FAILURE": "ML-Modell nicht verwendbar.",
    "WORKFLOW_TIMEOUT": "Zeitlimit des Workflows überschritten.",
    "INTERNAL_ERROR": "Interner Fehler (Details nur im Server-Log).",
}
NO_ACTION_NOTE = "Die KI unterstützt die Entscheidung. Es wird keine Kundenkommunikation automatisch versendet."


def _text(value: object, limit: int = 300) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _items(values, limit: int = 8, length: int = 300) -> list[str]:
    return [_text(value, length) for value in list(values)[:limit]]


class StepDetails(BaseModel):
    """Collapsible card details. Reasoning is a short summary, never chain-of-thought."""

    model_config = ConfigDict(extra="forbid")
    evidence: list[str] = Field(default_factory=list, max_length=12)
    unknowns: list[str] = Field(default_factory=list, max_length=12)
    reasoning_summary: str = Field(default="", max_length=700)
    confidence: str = Field(default="", max_length=80)
    data_source: str = Field(default="", max_length=300)
    data_status: StatementKind = "UNKNOWN"
    simulated: bool = False


class StepError(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: ErrorKind
    message: str = Field(max_length=300)
    retries: int = Field(ge=0)
    fallback: str = Field(max_length=200)


class StepPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    step_id: str
    step_name: str
    step_type: StepType
    parallel_group: str | None = None


class DecisionView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["APPROVE", "REJECT", "REQUEST_REANALYSIS"]
    time: str
    comment: str = Field(default="", max_length=500)


class WorkflowOutcome(BaseModel):
    """Content of the approval card and of the final result."""

    model_config = ConfigDict(extra="forbid")
    workflow_id: str
    version: int
    workflow_status: WorkflowStatus
    previous_workflow_id: str | None = None
    reanalysis_round: int = 0
    max_reanalyses: int = 0
    reanalysis_allowed: bool = False
    location: str | None = None
    simulated: bool = False
    summary: str = Field(max_length=1600)
    summary_source: Literal["AGENT", "CODE_FALLBACK", "NONE"] = "NONE"
    overall_level: str
    insurance_risk: str = "UNKNOWN"
    insurance_relevance: list[str] = Field(default_factory=list)
    claims_relevance: str = "UNKNOWN"
    claims_summary: str = ""
    measures: list[str] = Field(default_factory=list)
    devils_advocate_verdict: str | None = None
    governance_findings: list[str] = Field(default_factory=list)
    confidence: str = "UNKNOWN"
    data_quality: str = "UNKNOWN"
    unknowns: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    human_approval_required: bool = False
    approval_reason: str = ""
    decisions: list[DecisionView] = Field(default_factory=list)
    note: str = NO_ACTION_NOTE


class WorkflowEvent(BaseModel):
    """One message of the live stream (Server-Sent Events) or of a replay."""

    model_config = ConfigDict(extra="forbid")
    workflow_id: str
    event: EventName
    sequence: int = Field(ge=1)
    time: str = Field(default_factory=now_iso)
    step_id: str | None = None
    step_name: str | None = None
    step_type: StepType | None = None
    status: NodeStatus | None = None
    started_at: str | None = None
    finished_at: str | None = None
    duration_ms: int | None = None
    retries: int = Field(default=0, ge=0)
    parallel_group: str | None = None
    summary: str = Field(default="", max_length=400)
    result: StepDetails | None = None
    error: StepError | None = None
    message: str = Field(default="", max_length=700)
    simulated: bool = False
    previous_workflow_id: str | None = None
    steps: list[StepPlan] | None = None
    outcome: WorkflowOutcome | None = None


# ---- derivation from the state ---------------------------------------------------------


def step_type(record: NodeRecord) -> StepType:
    if record.kind == "HUMAN":
        return "HUMAN"
    if record.name == "ml_assessment":
        return "ML"
    return "AI AGENT" if record.kind == "AGENT" else "CODE"


def is_simulated(state: WeatherRiskWorkflowState) -> bool:
    return state.simulated or state.request.provider == "simulated"


def no_approval_text(state: WeatherRiskWorkflowState) -> str:
    routing = state.routing
    if state.automation_level < 2:
        reason = f"Automatisierungsstufe {state.automation_level}, keine Massnahmenvorschläge"
    elif routing:
        reason = f"Risk Level {routing.level}, {PATH_LABELS[routing.path]}, keine Eskalationsregel ausgelöst"
    else:
        reason = "Workflow vor dem Routing beendet"
    return f"Keine menschliche Freigabe erforderlich (Routing-Regel: {reason})"


def approval_reason(state: WeatherRiskWorkflowState) -> str:
    if not state.human_approval_required:
        return no_approval_text(state)
    reasons = []
    if state.routing and state.routing.human_approval_required:
        reasons.append(f"Routing-Regel (Risk Level {state.routing.level})")
    if any(g.gate == "governance_gate" and g.decision == "HUMAN_REVIEW" for g in state.gates):
        reasons.append("Governance-Gate: HUMAN_REVIEW")
    return "Menschliche Freigabe erforderlich – Auslöser: " + ("; ".join(reasons) or "Eskalationsregel")


def _skip_reason(state: WeatherRiskWorkflowState, record: NodeRecord) -> str:
    routing = state.routing
    agent = NODE_AGENT.get(record.name)
    if routing and agent in routing.skipped_agents:
        return f"Übersprungen – Risiko {routing.level} (Routing-Regel)"
    if record.name == "human_gate" and record.detail.startswith("Keine menschliche Freigabe"):
        return no_approval_text(state)
    return f"Übersprungen – {record.detail}" if record.detail else "Übersprungen"


def _error(state: WeatherRiskWorkflowState, record: NodeRecord, last_errors: dict[str, str]) -> StepError:
    kind = last_errors.get(record.name)
    if kind is None:
        own = [e.kind for e in state.errors if e.node == record.name]
        general = [e.kind for e in state.errors if e.node == "workflow"]
        kind = (own or general or ["INTERNAL_ERROR"])[-1]
    return StepError(
        category=kind, message=ERROR_TEXTS[kind], retries=max(record.attempts - 1, 0),  # type: ignore[arg-type]
        fallback=FALLBACKS.get(record.name, NO_FALLBACK),
    )


def _last_gate(state: WeatherRiskWorkflowState, name: str):
    return next((g for g in reversed(state.gates) if g.gate == name), None)


def _agent_details(state: WeatherRiskWorkflowState, agent: str) -> tuple[str, StepDetails] | None:
    """Only validated output stored in the state is ever shown."""
    output = getattr(state, AGENT_FIELDS[agent])
    if output is None:
        return None
    reasoning = output.summary
    evidence: list[str] = []
    if agent == "weather_data":
        evidence = list(output.notable_conditions) + [f"Parameter: {p}" for p in output.relevant_parameters]
        reasoning = f"Datenstatus laut Agent: {output.data_status}"
    elif agent == "weather_risk":
        evidence = [f"{a.event_type} {a.risk_level}: {e}" for a in output.assessments for e in a.evidence]
        reasoning = " ".join(f"{a.event_type}: {a.reasoning_summary} (Confidence {a.confidence})" for a in output.assessments)
    elif agent == "insurance":
        evidence = [f"{i.topic} / {i.asset_class}: {i.description} [{i.possible_relevance}, {i.statement_kind}]" for i in output.impacts]
        reasoning = "Hypothesen zur möglichen Relevanz – keine Schadenprognose, keine Versicherungsbewertung."
    elif agent == "claims":
        evidence = [f"Kategorie: {c}" for c in output.claim_categories] + [f"Vorbereitung: {a}" for a in output.preparation_areas]
        reasoning = f"Relevanz {output.claims_relevance}; Schadenvolumen UNKNOWN (keine Betriebsdaten)."
    elif agent == "prevention":
        evidence = [f"{m.category}: {m.description}" for m in output.measures]
        reasoning = "Vorschläge für Menschen – nichts wird ausgeführt oder an Kunden gesendet."
    elif agent == "governance":
        evidence = [f"{f.severity} – {f.area}: {f.description}" for f in output.findings]
        reasoning = f"Menschliche Aufsicht erforderlich: {'ja' if output.human_oversight_required else 'nein'}"
    elif agent == "devils_advocate":
        evidence = list(output.challenges) + [f"Widerspruch: {c}" for c in output.contradictions]
        reasoning = (
            f"Verdict {output.verdict}; Daten ausreichend: {'ja' if output.data_sufficient else 'nein'}; "
            f"Risiko möglicherweise überschätzt: {'ja' if output.risk_possibly_overstated else 'nein'}"
        )
    elif agent == "orchestrator":
        evidence = [f"Unsicherheit: {u}" for u in output.uncertainties] + [f"Widerspruch: {c}" for c in output.contradictions]
        reasoning = "Synthese ohne KI (Code-Fallback)." if state.final_summary_source == "CODE_FALLBACK" else "Synthese der validierten Teilergebnisse."
    source = (
        "Programmcode (Fallback)" if agent == "orchestrator" and state.final_summary_source == "CODE_FALLBACK"
        else f"Validierte Agent-Ausgabe ({type(output).__name__}) · Modell {state.llm_model or 'unbekannt'}"
    )
    confidence = (
        ", ".join(dict.fromkeys(a.confidence for a in output.assessments)) if agent == "weather_risk"
        else f"{state.confidence} (Obergrenze des Workflows)"
    )
    return _text(_agent_line(agent, output), 400), StepDetails(
        evidence=_items(evidence, 12), unknowns=_items(output.unknowns, 12), reasoning_summary=_text(reasoning, 700),
        confidence=_text(confidence, 80),
        data_source=_text(source), data_status="INFERENCE", simulated=is_simulated(state),
    )


def _agent_line(agent: str, output) -> str:
    """The one- or two-line result shown on an agent card (validated fields only)."""
    if agent == "weather_risk":
        order = ["UNKNOWN", "LOW", "MODERATE", "HIGH", "SEVERE"]
        levels = [a.risk_level for a in output.assessments]
        top = max(levels, key=lambda level: order.index(level) if level in order else 0)
        relevant = [a for a in output.assessments if a.risk_level in ("MODERATE", "HIGH", "SEVERE")] or output.assessments
        events = ", ".join(dict.fromkeys(a.event_type for a in relevant))
        confidence = ", ".join(dict.fromkeys(a.confidence for a in output.assessments))
        return f"Risiko: {top} · Ereignisse: {events} · Confidence: {confidence}"
    if agent == "claims":
        return f"Relevanz: {output.claims_relevance} · Schadenvolumen: {output.claims_volume}"
    if agent == "devils_advocate":
        return f"Verdict: {output.verdict.replace('_', ' ')} · {output.summary}"
    return output.summary


def describe(state: WeatherRiskWorkflowState, record: NodeRecord) -> tuple[str, StepDetails | None]:
    """Summary and details of a completed (or waiting) step, derived from the state only."""
    simulated = is_simulated(state)
    weather_kind: StatementKind = "SIMULATED" if simulated else "FACT"
    source = state.weather_data_source or ("SIMULATED DATA (Testdaten)" if simulated else "Open-Meteo via MCP (modelliert)")
    name = record.name
    if name in NODE_AGENT:
        found = _agent_details(state, NODE_AGENT[name])
        return found if found else (_text(record.detail or "Keine validierte Ausgabe"), None)
    if name == "input_validation":
        origin = "simulierte Testdaten" if simulated else "echte Daten (modelliert)"
        return f"Ort «{_text(state.request.place, 100)}» geprüft; Datenquelle: {origin}.", StepDetails(
            data_source="Eingabe im Chat", data_status="FACT", simulated=False,
            reasoning_summary="Länge und Zeichen der Eingabe werden vom Programmcode geprüft.",
        )
    if name == "fetch_weather":
        problem = any(e.node == "fetch_weather" for e in state.errors)
        summary = "Aktuelle Wetterdaten geladen; Prognose nicht verfügbar." if problem else "Aktuelle Wetterdaten und 24-Stunden-Prognose geladen."
        return f"Quelle: {'SIMULATED DATA' if simulated else _text(source, 120)} · {summary}", StepDetails(
            data_source=_text(source), data_status=weather_kind, simulated=simulated,
            reasoning_summary="Werte werden erst nach dem Data Quality Gate verwendet.",
            unknowns=["Prognose nicht verfügbar; Prognoserisiken bleiben UNKNOWN."] if problem else [],
        )
    if name == "data_quality_gate":
        quality, gate = state.weather_data_quality, _last_gate(state, "data_quality_gate")
        checks = quality.checks if quality else []
        return (
            f"Datenqualität {quality.status if quality else 'UNKNOWN'} → Gate {gate.decision if gate else 'UNKNOWN'}",
            StepDetails(
                evidence=_items([f"{'✔' if c.passed else '✘'} {c.name}: {c.detail}" for c in checks], 12),
                unknowns=_items([c.detail for c in checks if not c.passed]),
                reasoning_summary=_text("; ".join(gate.reasons) if gate else ""),
                data_source=_text(source), data_status=weather_kind, simulated=simulated,
            ),
        )
    if name == "ml_assessment":
        ml = state.ml_prediction
        if ml is None:
            return _text(record.detail or "Kein ML-Ergebnis"), None
        return f"ML-Vorhersage: {ml.label} ({ml.model_name} {ml.model_version}); ändert keine Stufe.", StepDetails(
            data_source=_text(f"{ml.model_name} {ml.model_version}"), data_status="INFERENCE", simulated=simulated,
            reasoning_summary="Das ML-Ergebnis wird angezeigt und an den Risiko-Agent übergeben, ändert aber keine Regelstufe.",
        )
    if name == "risk_assessment":
        events = ", ".join(f"{e.event_type}={e.level}" for e in state.detected_weather_risks)
        evidence = [
            f"{e.event_type} · {i.name}: {'UNKNOWN' if i.value is None else f'{i.value} {i.unit}'} → {i.level} ({i.rule})"
            for e in state.detected_weather_risks for i in e.indicators
        ]
        return f"Höchste bewertbare Wetterstufe: {state.severe_weather_risk_level} ({events})", StepDetails(
            evidence=_items(evidence, 12),
            unknowns=_items(["Nicht bewertet: " + ", ".join(state.unassessed_events)] if state.unassessed_events else []),
            reasoning_summary="Regelbasierte, illustrative Schwellen (Programmcode, kein LLM). Kein Versicherungsrisiko.",
            data_source=_text(source), data_status="INFERENCE", simulated=simulated,
        )
    if name == "risk_router":
        routing = state.routing
        if routing is None:
            return "Kein Routing", None
        return (
            f"{routing.level} → {PATH_LABELS[routing.path]} · {len(routing.agents)} KI-Agents · "
            f"Human-Freigabe {'erforderlich' if routing.human_approval_required else 'nicht erforderlich'}",
            StepDetails(
                evidence=_items(routing.reasons), data_status="INFERENCE", simulated=simulated,
                reasoning_summary="Routing-Regeln sind Daten im Code (routing.DEFAULT_RULES); kein LLM entscheidet.",
                data_source="Programmcode (routing.decide_route)",
            ),
        )
    if name in ("risk_quality_gate", "governance_gate", "quality_gate"):
        gate = _last_gate(state, name)
        if gate is None:
            return _text(record.detail or "Gate ausgeführt"), None
        return f"Gate-Entscheid: {gate.decision}", StepDetails(
            evidence=_items(gate.reasons), data_source="Programmcode (gates)", data_status="FACT",
            reasoning_summary="Programmatische Prüfung; ein Gate kann nur eskalieren oder stoppen.", simulated=simulated,
        )
    if name == "fan_in":
        return _text(record.detail or "Ergebnisse zusammengeführt"), StepDetails(
            data_source="Programmcode (team.fan_in)", data_status="FACT", simulated=simulated,
            reasoning_summary="Wartet auf alle parallelen Analysen und übernimmt nur validierte Ergebnisse.",
        )
    if name == "human_gate":
        if record.status == "WAITING":
            return "Wartet auf eine menschliche Entscheidung: Freigeben, Ablehnen oder Neu analysieren.", StepDetails(
                reasoning_summary=approval_reason(state), data_source="Mensch", data_status="FACT",
            )
        decision = state.human_decisions[-1] if state.human_decisions else None
        if decision:
            return f"Entscheidung: {DECISION_LABELS[decision.action]} ({decision.action})" + (f" – «{_text(decision.comment, 200)}»" if decision.comment else ""), StepDetails(
                evidence=[f"Zeitpunkt: {decision.time}", "Keine Identität erfasst"], data_source="Mensch", data_status="FACT",
            )
    return _text(record.detail), None


def outcome(state: WeatherRiskWorkflowState, max_reanalyses: int) -> WorkflowOutcome:
    final, insurance, claims = state.final_summary, state.insurance_impacts, state.claims_impacts
    unknowns = list(dict.fromkeys(state.unknowns + (final.unknowns if final else [])))
    return WorkflowOutcome(
        workflow_id=state.workflow_id, version=state.version, workflow_status=state.workflow_status,
        previous_workflow_id=state.previous_workflow_id, reanalysis_round=state.reanalysis_round,
        max_reanalyses=max_reanalyses, reanalysis_allowed=state.reanalysis_round < max_reanalyses,
        location=state.location, simulated=is_simulated(state),
        summary=_text(final.summary if final else "Keine Zusammenfassung verfügbar.", 1600),
        summary_source=state.final_summary_source, overall_level=state.severe_weather_risk_level,
        insurance_risk=state.insurance_risk,
        insurance_relevance=_items(
            ([insurance.summary] if insurance else [])
            + [f"{i.topic} / {i.asset_class}: {i.possible_relevance} ({i.statement_kind})" for i in (insurance.impacts if insurance else [])],
            12,
        ),
        claims_relevance=claims.claims_relevance if claims else "UNKNOWN",
        claims_summary=_text(claims.summary, 600) if claims else "",
        measures=_items([f"{m.category}: {m.description}" for m in state.prevention_recommendations.measures] if state.prevention_recommendations else []),
        devils_advocate_verdict=state.devil_advocate_findings.verdict if state.devil_advocate_findings else None,
        governance_findings=_items([f"{f.severity} – {f.area}: {f.description}" for f in state.governance_findings.findings] if state.governance_findings else [], 12),
        confidence=state.confidence,
        data_quality=state.weather_data_quality.status if state.weather_data_quality else "UNKNOWN",
        unknowns=_items(unknowns, 12), errors=_items(dict.fromkeys(f"{e.kind}: {ERROR_TEXTS[e.kind]}" for e in state.errors)),
        human_approval_required=state.human_approval_required, approval_reason=_text(approval_reason(state), 600),
        decisions=[DecisionView(action=d.action, time=d.time, comment=d.comment) for d in state.human_decisions],
    )


# ---- the stream ------------------------------------------------------------------------


class EventStream:
    """Turns state changes into validated events and hands them to a sink (e.g. an SSE queue).

    ``publish_steps`` compares every node with what was last sent, so the engine only has to
    say *that* something changed. A failing sink or an invalid event never breaks the workflow.
    """

    def __init__(self, workflow_id: str, sink: Callable[[WorkflowEvent], None]):
        self.workflow_id, self.sink = workflow_id, sink
        self.sequence = 0
        self._sent: dict[str, tuple[str, int]] = {}

    def emit(self, **fields) -> None:
        try:
            event = WorkflowEvent(workflow_id=self.workflow_id, sequence=self.sequence + 1, **fields)
        except ValidationError:
            logger.warning("Workflow event dropped: failed validation", exc_info=True)
            return
        self.sequence += 1
        try:
            self.sink(event)
        except Exception:
            logger.warning("Workflow event sink failed", exc_info=True)

    def started(self, state: WeatherRiskWorkflowState) -> None:
        plan = [
            StepPlan(step_id=r.name, step_name=STEP_NAMES[r.name], step_type=step_type(r), parallel_group=PARALLEL_GROUPS.get(r.name))
            for r in state.nodes
        ]
        for record in state.nodes:
            self._sent[record.name] = (record.status, 0)
        previous = f" · Neuanalyse von {state.previous_workflow_id}" if state.previous_workflow_id else ""
        self.emit(
            event="WORKFLOW_STARTED", steps=plan, simulated=is_simulated(state),
            previous_workflow_id=state.previous_workflow_id,
            message=f"Workflow {state.workflow_id} gestartet für «{_text(state.request.place, 100)}»{previous}.",
        )

    def step(self, state: WeatherRiskWorkflowState, record: NodeRecord, last_errors: dict[str, str]) -> None:
        retries = max(record.attempts - 1, 0)
        fields: dict = dict(
            event="STEP_STATUS_CHANGED", step_id=record.name, step_name=STEP_NAMES[record.name],
            step_type=step_type(record), status=record.status, started_at=record.started_at,
            finished_at=record.ended_at if record.status in ("COMPLETED", "FAILED") else None,
            duration_ms=record.duration_ms if record.status in ("COMPLETED", "FAILED") else None,
            retries=retries, parallel_group=PARALLEL_GROUPS.get(record.name),
            simulated=is_simulated(state) and record.name not in ("input_validation", "human_gate"),
        )
        if record.status == "RUNNING":
            fields["summary"] = (
                f"Wiederholung {retries} nach {last_errors.get(record.name, 'Fehler')} …" if retries else "Läuft …"
            )
        elif record.status == "SKIPPED":
            fields["summary"] = _skip_reason(state, record)
        elif record.status == "FAILED":
            error = _error(state, record, last_errors)
            fields["error"] = error
            fields["summary"] = f"{error.category}: {error.message}"
        else:
            summary, details = describe(state, record)
            fields["summary"], fields["result"] = summary, details
        self.emit(**fields)

    def publish_steps(self, state: WeatherRiskWorkflowState, last_errors: dict[str, str] | None = None) -> None:
        for record in state.nodes:
            agent = NODE_AGENT.get(record.name)
            if record.status == "COMPLETED" and agent and getattr(state, AGENT_FIELDS[agent]) is None:
                continue  # shown once the validated output has been stored (fan-in)
            key = (record.status, max(record.attempts - 1, 0))
            if self._sent.get(record.name) != key:
                self._sent[record.name] = key
                self.step(state, record, last_errors or {})

    def routing(self, state: WeatherRiskWorkflowState) -> None:
        routing = state.routing
        if routing is None:
            return
        def names(agents) -> str:
            return ", ".join(STEP_NAMES[AGENT_NODES[a]] for a in agents) or "–"

        self.emit(
            event="ROUTING_DECISION", step_id="risk_router",
            message=_text(
                f"Routing-Entscheidung (Code): Risiko {routing.level} → {PATH_LABELS[routing.path]}. "
                f"Ausgeführt: {names(routing.agents)}. Übersprungen: {names(routing.skipped_agents)}. "
                f"Human-Freigabe: {'erforderlich' if routing.human_approval_required else 'nicht erforderlich'}. "
                + " · ".join(routing.reasons),
                700,
            ),
        )

    def finished(self, state: WeatherRiskWorkflowState, max_reanalyses: int) -> None:
        self.publish_steps(state)
        self.emit(
            event="WORKFLOW_FINISHED", status=None, outcome=outcome(state, max_reanalyses),
            simulated=is_simulated(state), previous_workflow_id=state.previous_workflow_id,
            message=f"Workflow-Status: {state.workflow_status}",
        )

    def error(self, message: str) -> None:
        self.emit(event="STREAM_ERROR", message=_text(message, 300))


def replay(state: WeatherRiskWorkflowState, max_reanalyses: int) -> list[WorkflowEvent]:
    """Events of a stored workflow, e.g. to reload it in the chat or after a decision."""
    events: list[WorkflowEvent] = []
    stream = EventStream(state.workflow_id, events.append)
    stream.started(state)
    for record in state.nodes:
        stream.step(state, record, {})
        if record.name == "risk_router":
            stream.routing(state)
    stream.emit(
        event="WORKFLOW_FINISHED", outcome=outcome(state, max_reanalyses), simulated=is_simulated(state),
        previous_workflow_id=state.previous_workflow_id, message=f"Workflow-Status: {state.workflow_status}",
    )
    return events
