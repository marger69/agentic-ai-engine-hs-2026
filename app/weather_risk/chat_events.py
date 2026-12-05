"""Chat view of the programmatic workflow: validated events derived from the workflow state.

The chat only *shows* the workflow. Nothing here decides what happens next: every event is
built from the ``WeatherRiskWorkflowState`` that the workflow code (``team.Engine``) writes.

Language: the events carry no UI language. Everything the program code says is a message
**code** with parameters (``Msg``, e.g. ``summary.skipped_routing`` with ``{"level": "LOW"}``);
the browser translates it (``app/ui/i18n/locales/*.json``). Parameters are English codes
(LOW, SKIPPED, APPROVE …) or data. Free text (``text`` and some details) is validated agent
output, written by the LLM in the run's ``output_language``. Each event is a Pydantic model;
an event that fails validation is dropped, not sent. Texts contain no stack traces, secrets
or chain-of-thought (agents return a short reasoning *summary* only).
"""

import logging
from typing import Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.weather_risk.common import StatementKind
from app.weather_risk.routing import STAGES
from app.weather_risk.state import (
    AGENT_FIELDS, AGENT_NODES, ErrorKind, NodeRecord, NodeStatus, OutputLanguage, WeatherRiskWorkflowState,
    WorkflowStatus, now_iso,
)

logger = logging.getLogger(__name__)

EventName = Literal[
    "WORKFLOW_STARTED", "STEP_STATUS_CHANGED", "ROUTING_DECISION", "WORKFLOW_FINISHED", "STREAM_ERROR",
]
StepType = Literal["CODE", "AI AGENT", "ML", "HUMAN"]
ParamValue = str | int | float | bool | list[str] | None

# Base names, language-neutral. The browser builds the display name per language:
# AI agents "<name> KI-Agent / AI Agent / Agent IA <name> / <name> AIエージェント" (the agent's
# English name is kept), code steps "<translated step> (Code)" via workflow.step.<step_id>.
STEP_NAMES = {
    "input_validation": "Input validation",
    "fetch_weather": "Load weather data",
    "data_quality_gate": "Check data quality",
    "ml_assessment": "ML risk model (optional)",
    "risk_assessment": "Rule-based risk assessment",
    "risk_router": "Routing decision",
    "weather_analysis": "Weather Data Analyst",
    "weather_risk_agent": "Severe Weather Risk",
    "risk_quality_gate": "Risk quality check",
    "insurance_impact": "Insurance Impact",
    "claims_impact": "Claims Impact",
    "prevention": "Prevention & Customer Support",
    "fan_in": "Merge results",
    "governance_review": "Risk & Governance",
    "devils_advocate": "Devil's Advocate",
    "governance_gate": "Governance gate",
    "orchestrator_summary": "Weather Orchestrator",
    "quality_gate": "Final quality check",
    "human_gate": "Human approval",
}
NODE_AGENT = {node: agent for agent, node in AGENT_NODES.items()}
AGENT_NAMES = {agent: STEP_NAMES[node] for agent, node in AGENT_NODES.items()}
# Agents of one stage run in parallel (ADK Workflow fan-out, see adk_team_workflow.py).
PARALLEL_GROUPS = {
    AGENT_NODES[agent]: stage for stage, agents in STAGES if len(agents) > 1 for agent in agents
}
# What happens when a step fails (mirrors team.OPTIONAL_AGENTS and the ML step): message codes.
FALLBACKS = {
    "weather_analysis": "fallback.without_weather_analyst",
    "orchestrator_summary": "fallback.code_summary",
    "ml_assessment": "fallback.without_ml",
}
NO_FALLBACK = "fallback.none"


def _text(value: object, limit: int = 300) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _items(values, limit: int = 8, length: int = 300) -> list[str]:
    return [_text(value, length) for value in list(values)[:limit]]


class Msg(BaseModel):
    """A translatable message: an i18n key and its parameters (codes or data, never UI text)."""

    model_config = ConfigDict(extra="forbid")
    code: str = Field(pattern=r"^[a-z_]+(\.[A-Za-z_]+)+$", max_length=80)
    params: dict[str, ParamValue] = Field(default_factory=dict)


def msg(code: str, **params: ParamValue) -> Msg:
    return Msg(code=code, params={k: (_text(v, 200) if isinstance(v, str) else v) for k, v in params.items()})


class StepDetails(BaseModel):
    """Collapsible card details. Reasoning is a short summary, never chain-of-thought.

    ``evidence``, ``unknowns`` and ``reasoning_text`` are data or validated agent text
    (language of the run); ``reasoning`` and ``data_source`` are translatable messages.
    """

    model_config = ConfigDict(extra="forbid")
    evidence: list[str] = Field(default_factory=list, max_length=12)
    unknowns: list[str] = Field(default_factory=list, max_length=12)
    reasoning: Msg | None = None
    reasoning_text: str = Field(default="", max_length=700)
    confidence: str = Field(default="", max_length=80)
    data_source: Msg | None = None
    data_status: StatementKind = "UNKNOWN"
    simulated: bool = False


class StepError(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: ErrorKind
    retries: int = Field(ge=0)
    fallback: str = Field(max_length=60)  # message code, e.g. fallback.none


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
    ui_language: OutputLanguage | None = None


class WorkflowOutcome(BaseModel):
    """Content of the approval card and of the final result."""

    model_config = ConfigDict(extra="forbid")
    workflow_id: str
    version: int
    workflow_status: WorkflowStatus
    output_language: OutputLanguage = "de"
    previous_workflow_id: str | None = None
    reanalysis_round: int = 0
    max_reanalyses: int = 0
    reanalysis_allowed: bool = False
    location: str | None = None
    simulated: bool = False
    summary: str = Field(default="", max_length=1600)  # agent text (or code fallback); "" = none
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
    errors: list[ErrorKind] = Field(default_factory=list)
    human_approval_required: bool = False
    approval: Msg
    decisions: list[DecisionView] = Field(default_factory=list)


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
    summary: Msg | None = None  # one-line result of the program code (translated in the browser)
    text: str = Field(default="", max_length=400)  # validated agent text (language of the run)
    result: StepDetails | None = None
    error: StepError | None = None
    message: Msg | None = None
    simulated: bool = False
    output_language: OutputLanguage | None = None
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


def approval_message(state: WeatherRiskWorkflowState) -> Msg:
    """Why a human approval is (not) required, as a message code."""
    routing = state.routing
    if not state.human_approval_required:
        if state.automation_level < 2:
            return msg("approval.not_required_automation", automation_level=state.automation_level)
        if routing:
            return msg("approval.not_required_routing", level=routing.level, path=routing.path)
        return msg("approval.not_required_stopped")
    by_rule = bool(routing and routing.human_approval_required)
    by_gate = any(g.gate == "governance_gate" and g.decision == "HUMAN_REVIEW" for g in state.gates)
    level = routing.level if routing else None
    if by_rule and by_gate:
        return msg("approval.required_rule_and_gate", level=level)
    if by_rule:
        return msg("approval.required_rule", level=level)
    if by_gate:
        return msg("approval.required_gate")
    return msg("approval.required_other")


def _skip_message(state: WeatherRiskWorkflowState, record: NodeRecord) -> Msg:
    routing = state.routing
    agent = NODE_AGENT.get(record.name)
    if routing and agent in routing.skipped_agents:
        return msg("summary.skipped_routing", level=routing.level)
    if record.name == "human_gate" and not state.human_approval_required:
        return approval_message(state)
    codes = {
        "ml_assessment": "summary.skipped_no_ml", "risk_quality_gate": "summary.skipped_no_risk_agent",
        "fan_in": "summary.skipped_no_impact", "governance_gate": "summary.skipped_no_governance",
    }
    return msg(codes.get(record.name, "summary.skipped"))


def _error(state: WeatherRiskWorkflowState, record: NodeRecord, last_errors: dict[str, str]) -> StepError:
    kind = last_errors.get(record.name)
    if kind is None:
        own = [e.kind for e in state.errors if e.node == record.name]
        general = [e.kind for e in state.errors if e.node == "workflow"]
        kind = (own or general or ["INTERNAL_ERROR"])[-1]
    return StepError(
        category=kind, retries=max(record.attempts - 1, 0),  # type: ignore[arg-type]
        fallback=FALLBACKS.get(record.name, NO_FALLBACK),
    )


def _last_gate(state: WeatherRiskWorkflowState, name: str):
    return next((g for g in reversed(state.gates) if g.gate == name), None)


def _agent_line(agent: str, output) -> tuple[Msg | None, str]:
    """The one- or two-line result of an agent card: a code line and/or the agent's own text."""
    if agent == "weather_risk":
        order = ["UNKNOWN", "LOW", "MODERATE", "HIGH", "SEVERE"]
        top = max((a.risk_level for a in output.assessments), key=lambda lv: order.index(lv) if lv in order else 0)
        relevant = [a for a in output.assessments if a.risk_level in ("MODERATE", "HIGH", "SEVERE")] or output.assessments
        events = list(dict.fromkeys(a.event_type for a in relevant))
        confidence = ", ".join(dict.fromkeys(a.confidence for a in output.assessments))
        return msg("summary.agent_weather_risk", level=top, events=events, confidence=confidence), ""
    if agent == "claims":
        return msg("summary.agent_claims", relevance=output.claims_relevance, volume=output.claims_volume), ""
    if agent == "devils_advocate":
        return msg("summary.agent_devils_advocate", verdict=output.verdict), _text(output.summary, 400)
    return None, _text(output.summary, 400)


def _agent_details(state: WeatherRiskWorkflowState, agent: str) -> tuple[Msg | None, str, StepDetails] | None:
    """Only validated output stored in the state is ever shown."""
    output = getattr(state, AGENT_FIELDS[agent])
    if output is None:
        return None
    reasoning: Msg | None = None
    reasoning_text = ""
    evidence: list[str] = []
    if agent == "weather_data":
        evidence = list(output.notable_conditions) + [f"Parameter: {p}" for p in output.relevant_parameters]
        reasoning = msg("reasoning.weather_data", data_status=output.data_status)
    elif agent == "weather_risk":
        evidence = [f"{a.event_type} {a.risk_level}: {e}" for a in output.assessments for e in a.evidence]
        reasoning_text = " ".join(f"{a.event_type}: {a.reasoning_summary}" for a in output.assessments)
    elif agent == "insurance":
        evidence = [f"{i.topic} / {i.asset_class}: {i.description} [{i.possible_relevance}, {i.statement_kind}]" for i in output.impacts]
        reasoning = msg("reasoning.insurance")
    elif agent == "claims":
        evidence = [f"{c}" for c in output.claim_categories] + [f"{a}" for a in output.preparation_areas]
        reasoning = msg("reasoning.claims", relevance=output.claims_relevance)
    elif agent == "prevention":
        evidence = [f"{m.category}: {m.description}" for m in output.measures]
        reasoning = msg("reasoning.prevention")
    elif agent == "governance":
        evidence = [f"{f.severity} – {f.area}: {f.description}" for f in output.findings]
        reasoning = msg("reasoning.governance", oversight=output.human_oversight_required)
    elif agent == "devils_advocate":
        evidence = list(output.challenges) + list(output.contradictions)
        reasoning = msg(
            "reasoning.devils_advocate", verdict=output.verdict, sufficient=output.data_sufficient,
            overstated=output.risk_possibly_overstated,
        )
    elif agent == "orchestrator":
        evidence = list(output.uncertainties) + list(output.contradictions)
        fallback = state.final_summary_source == "CODE_FALLBACK"
        reasoning = msg("reasoning.orchestrator_fallback" if fallback else "reasoning.orchestrator")
    confidence = (
        ", ".join(dict.fromkeys(a.confidence for a in output.assessments)) if agent == "weather_risk" else state.confidence
    )
    source = (
        msg("source.code_fallback") if agent == "orchestrator" and state.final_summary_source == "CODE_FALLBACK"
        else msg("source.agent", schema=type(output).__name__, model=state.llm_model or "unknown")
    )
    line, text = _agent_line(agent, output)
    return line, text, StepDetails(
        evidence=_items(evidence, 12), unknowns=_items(output.unknowns, 12), reasoning=reasoning,
        reasoning_text=_text(reasoning_text, 700), confidence=_text(confidence, 80),
        data_source=source, data_status="INFERENCE", simulated=is_simulated(state),
    )


def describe(state: WeatherRiskWorkflowState, record: NodeRecord) -> tuple[Msg | None, str, StepDetails | None]:
    """(code line, agent text, details) of a completed or waiting step, from the state only."""
    simulated = is_simulated(state)
    weather_kind: StatementKind = "SIMULATED" if simulated else "FACT"
    source_name = "SIMULATED DATA" if simulated else (state.weather_data_source or "Open-Meteo (MCP)")
    weather_source = msg("source.weather", name=source_name)
    name = record.name
    if name in NODE_AGENT:
        found = _agent_details(state, NODE_AGENT[name])
        return found if found else (msg("summary.no_validated_output"), "", None)
    if name == "input_validation":
        return (
            msg("summary.input_ok_simulated" if simulated else "summary.input_ok_real", place=state.request.place),
            "",
            StepDetails(data_source=msg("source.input"), data_status="FACT", reasoning=msg("reasoning.input")),
        )
    if name == "fetch_weather":
        problem = any(e.node == "fetch_weather" for e in state.errors)
        return (
            msg("summary.fetch_no_forecast" if problem else "summary.fetch_ok", source=source_name), "",
            StepDetails(
                data_source=weather_source, data_status=weather_kind, simulated=simulated,
                reasoning=msg("reasoning.fetch"),
            ),
        )
    if name == "data_quality_gate":
        quality, gate = state.weather_data_quality, _last_gate(state, "data_quality_gate")
        checks = quality.checks if quality else []
        return (
            msg("summary.data_quality", quality=quality.status if quality else "UNKNOWN",
                decision=gate.decision if gate else "UNKNOWN"),
            "",
            StepDetails(
                evidence=_items([f"{'✔' if c.passed else '✘'} {c.name}" for c in checks], 12),
                data_source=weather_source, data_status=weather_kind, simulated=simulated,
                reasoning=msg("reasoning.gate"),
            ),
        )
    if name == "ml_assessment":
        ml = state.ml_prediction
        if ml is None:
            return msg("summary.no_ml_result"), "", None
        return msg("summary.ml", label=ml.label, model=f"{ml.model_name} {ml.model_version}"), "", StepDetails(
            data_source=msg("source.ml", model=f"{ml.model_name} {ml.model_version}"), data_status="INFERENCE",
            simulated=simulated, reasoning=msg("reasoning.ml"),
        )
    if name == "risk_assessment":
        events = ", ".join(f"{e.event_type}={e.level}" for e in state.detected_weather_risks)
        evidence = [
            f"{e.event_type} · {i.name}: {'UNKNOWN' if i.value is None else f'{i.value} {i.unit}'} → {i.level}"
            for e in state.detected_weather_risks for i in e.indicators
        ]
        return msg("summary.risk_assessment", level=state.severe_weather_risk_level, events=events), "", StepDetails(
            evidence=_items(evidence, 12), unknowns=_items(state.unassessed_events),
            reasoning=msg("reasoning.risk_assessment"), data_source=msg("source.code", module="events.py"),
            data_status="INFERENCE", simulated=simulated,
        )
    if name == "risk_router":
        routing = state.routing
        if routing is None:
            return msg("summary.no_routing"), "", None
        return (
            msg("summary.routing_approval" if routing.human_approval_required else "summary.routing_no_approval",
                level=routing.level, path=routing.path, count=len(routing.agents)),
            "",
            StepDetails(
                evidence=[f"Topic: {t.topic} ({', '.join(t.events)})" for t in routing.topics][:12],
                reasoning=msg("reasoning.routing"), data_source=msg("source.code", module="routing.py"),
                data_status="INFERENCE", simulated=simulated,
            ),
        )
    if name in ("risk_quality_gate", "governance_gate", "quality_gate"):
        gate = _last_gate(state, name)
        if gate is None:
            return msg("summary.gate_done"), "", None
        return msg("summary.gate", decision=gate.decision), "", StepDetails(
            data_source=msg("source.code", module="gates.py"), data_status="FACT",
            reasoning=msg("reasoning.gate"), simulated=simulated,
        )
    if name == "fan_in":
        planned = [a for a in (state.routing.agents if state.routing else []) if a in ("insurance", "claims", "prevention")]
        done = [a for a in planned if getattr(state, AGENT_FIELDS[a]) is not None]
        return msg("summary.fan_in", done=len(done), total=len(planned)), "", StepDetails(
            data_source=msg("source.code", module="team.py"), data_status="FACT", simulated=simulated,
            reasoning=msg("reasoning.fan_in"),
        )
    if name == "human_gate":
        if record.status == "WAITING":
            return msg("summary.waiting_approval"), "", StepDetails(
                reasoning=approval_message(state), data_source=msg("source.human"), data_status="FACT",
            )
        decision = state.human_decisions[-1] if state.human_decisions else None
        if decision:
            return msg("summary.decision", action=decision.action), _text(decision.comment, 200), StepDetails(
                evidence=[decision.time], data_source=msg("source.human"), data_status="FACT",
            )
    return msg("summary.done"), "", None


def outcome(state: WeatherRiskWorkflowState, max_reanalyses: int) -> WorkflowOutcome:
    final, insurance, claims = state.final_summary, state.insurance_impacts, state.claims_impacts
    unknowns = list(dict.fromkeys(state.unknowns + (final.unknowns if final else [])))
    return WorkflowOutcome(
        workflow_id=state.workflow_id, version=state.version, workflow_status=state.workflow_status,
        output_language=state.request.output_language,
        previous_workflow_id=state.previous_workflow_id, reanalysis_round=state.reanalysis_round,
        max_reanalyses=max_reanalyses, reanalysis_allowed=state.reanalysis_round < max_reanalyses,
        location=state.location, simulated=is_simulated(state),
        summary=_text(final.summary, 1600) if final else "",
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
        unknowns=_items(unknowns, 12), errors=list(dict.fromkeys(e.kind for e in state.errors)),
        human_approval_required=state.human_approval_required, approval=approval_message(state),
        decisions=[
            DecisionView(action=d.action, time=d.time, comment=d.comment, ui_language=d.ui_language)
            for d in state.human_decisions
        ],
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
        message = (
            msg("message.started_reanalysis", workflow_id=state.workflow_id, place=state.request.place,
                previous=state.previous_workflow_id)
            if state.previous_workflow_id
            else msg("message.started", workflow_id=state.workflow_id, place=state.request.place)
        )
        self.emit(
            event="WORKFLOW_STARTED", steps=plan, simulated=is_simulated(state), message=message,
            previous_workflow_id=state.previous_workflow_id, output_language=state.request.output_language,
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
                msg("summary.retrying", retries=retries, category=last_errors.get(record.name, "INTERNAL_ERROR"))
                if retries else msg("summary.running")
            )
        elif record.status == "SKIPPED":
            fields["summary"] = _skip_message(state, record)
        elif record.status == "FAILED":
            error = _error(state, record, last_errors)
            fields["error"] = error
            fields["summary"] = msg("summary.failed", category=error.category)
        else:
            fields["summary"], fields["text"], fields["result"] = describe(state, record)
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
        self.emit(
            event="ROUTING_DECISION", step_id="risk_router",
            message=msg(
                "message.routing_approval" if routing.human_approval_required else "message.routing_no_approval",
                level=routing.level, path=routing.path,
                agents=[AGENT_NAMES[a] for a in routing.agents], skipped=[AGENT_NAMES[a] for a in routing.skipped_agents],
                topics=[t.topic for t in routing.topics],
            ),
        )

    def finished(self, state: WeatherRiskWorkflowState, max_reanalyses: int) -> None:
        self.publish_steps(state)
        self.emit(
            event="WORKFLOW_FINISHED", outcome=outcome(state, max_reanalyses),
            simulated=is_simulated(state), previous_workflow_id=state.previous_workflow_id,
            output_language=state.request.output_language,
            message=msg("message.finished", status=state.workflow_status),
        )

    def error(self, code: str = "errors.STREAM_FAILED") -> None:
        self.emit(event="STREAM_ERROR", message=msg(code))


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
        previous_workflow_id=state.previous_workflow_id, output_language=state.request.output_language,
        message=msg("message.finished", status=state.workflow_status),
    )
    return events
