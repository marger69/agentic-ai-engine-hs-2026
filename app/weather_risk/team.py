"""The programmatic workflow of the Weather Risk Intelligence Team.

CODE CONTROLS THE WORKFLOW. AI AGENTS PERFORM SPECIALISED REASONING.

Everything that decides what happens next lives here and in ``routing`` / ``gates``:
order, branching, parallel fan-out and fan-in, retries, timeouts, quality gates and the
human approval gate. Agents only return validated, structured outputs.
"""

import asyncio
import json
import logging
import time
from contextlib import contextmanager
from typing import Any, Awaitable, Callable

from pydantic import BaseModel, ValidationError

from app import config
from app.weather_risk import gates, workflow
from app.weather_risk.adk_team_workflow import graph_outline, run_team_workflow
from app.weather_risk.chat_events import EventStream
from app.weather_risk.agents import AGENTS, DEFAULT_QUESTION, build_payload, run_agent
from app.weather_risk.common import AGENT_LABELS, max_level
from app.weather_risk.events import detect_events, unevaluated_events
from app.weather_risk.gates import GateResult, OutputRejected
from app.weather_risk.ml import MLPrediction, load_configured_model, prepare_features
from app.weather_risk.observability import log_event
from app.weather_risk.outputs import AGENT_SCHEMAS, OrchestratorResult
from app.weather_risk.provider import (
    Forecast, WeatherProvider, create_provider, ensure_forecast_is_current, summarize_forecast,
)
from app.weather_risk.routing import DEFAULT_RULES, RoutingRules, decide_route
from app.weather_risk.settings import Settings, load_settings
from app.weather_risk.state import (
    AGENT_FIELDS, AGENT_NODES, AGENT_VERSION, Coordinates, HumanDecision, RequestInfo, Statement,
    WeatherRiskWorkflowState, now_iso,
)

logger = logging.getLogger(__name__)

# Agents whose failure is survivable: the workflow continues with a defined code fallback.
OPTIONAL_AGENTS = {"weather_data", "orchestrator"}
Runner = Callable[[str, dict], Awaitable[Any]]


class StepFailed(Exception):
    """A step failed after all permitted attempts."""

    def __init__(self, kind: str, node: str, message: str):
        super().__init__(message)
        self.kind, self.node, self.message = kind, node, message


class WorkflowStop(Exception):
    """Controlled early end; the workflow status has already been set."""


def classify(exc: Exception, role: str) -> str:
    """Map an exception to the documented error taxonomy."""
    if isinstance(exc, TimeoutError):
        return {"agent": "AGENT_TIMEOUT", "ml": "ML_MODEL_FAILURE"}.get(role, "PROVIDER_UNAVAILABLE")
    if isinstance(exc, (ValidationError, OutputRejected, ValueError, json.JSONDecodeError)):
        return {"agent": "INVALID_AGENT_OUTPUT", "ml": "ML_MODEL_FAILURE"}.get(role, "INVALID_WEATHER_DATA")
    return {"agent": "LLM_UNAVAILABLE", "ml": "ML_MODEL_FAILURE"}.get(role, "PROVIDER_UNAVAILABLE")


def near(request: RequestInfo) -> dict:
    """Coordinates of a place chosen in the place search, to resolve ambiguous Swiss names."""
    location = request.location
    if location is None or location.country != "CH":
        return {}
    return {"latitude": location.latitude, "longitude": location.longitude}


def input_problem(place: str, question: str = "") -> str | None:
    """The input validation rule (step "input_validation"); None means the input is valid.

    The API runs the same check before it starts a run from the chat, so an invalid place
    gets a clear message and no workflow is created.
    """
    place, question = place.strip(), question.strip()
    if (
        not 2 <= len(place) <= 100
        or any(ord(char) < 32 for char in place + question)
        or not any(char.isalnum() for char in place)
    ):
        return "Ungültiger Ort."
    if len(question) > 300:
        return "Frage ist zu lang."
    return None


def create_state(request: RequestInfo, settings: Settings | None = None) -> WeatherRiskWorkflowState:
    settings = settings or load_settings()
    return WeatherRiskWorkflowState(request=request, automation_level=settings.automation_level)


class Engine:
    def __init__(
        self, state: WeatherRiskWorkflowState, provider: WeatherProvider, settings: Settings,
        model, runner: Runner, rules: RoutingRules, events: EventStream | None = None,
    ):
        self.state, self.provider, self.settings = state, provider, settings
        self.model, self.runner, self.rules = model, runner, rules
        # Optional observer for the chat view. It only reads the state; it never steers.
        self.events = events
        self.last_errors: dict[str, str] = {}
        self.raw_current: dict | None = None
        self.raw_forecast: dict | None = None
        self.forecast_problem = ""
        self.fallbacks: set[str] = set()
        self._started = time.perf_counter()

    # ----- building blocks -------------------------------------------------------------

    def publish(self) -> None:
        """Tell the chat view that node states may have changed (no-op without an observer)."""
        if self.events is not None:
            self.events.publish_steps(self.state, self.last_errors)

    @contextmanager
    def node(self, name: str):
        record = self.state.node(name)
        record.status, record.started_at = "RUNNING", now_iso()
        self.publish()
        began = time.perf_counter()
        try:
            yield record
            if record.status == "RUNNING":
                record.status = "COMPLETED"
        except BaseException as exc:
            record.status = "FAILED"
            record.detail = record.detail or (
                str(exc) if isinstance(exc, (StepFailed, WorkflowStop)) else type(exc).__name__
            )
            raise
        finally:
            record.ended_at = now_iso()
            record.duration_ms = int((time.perf_counter() - began) * 1000)
            log_event(
                "workflow.node", workflow_id=self.state.workflow_id, node=name,
                status=record.status, duration_ms=record.duration_ms, attempts=record.attempts,
            )
            self.publish()

    def skip(self, name: str, detail: str) -> None:
        record = self.state.node(name)
        if record.status == "PENDING":
            record.status, record.detail = "SKIPPED", detail
            self.publish()

    def stop(self, status: str, kind: str, node: str, message: str) -> WorkflowStop:
        self.state.workflow_status = status  # type: ignore[assignment]
        self.state.fail(kind, node, message)
        return WorkflowStop(message)

    async def attempt(
        self, node: str, factory: Callable[[], Awaitable[Any]], *, timeout: float, role: str,
        gate: str | None = None, attempts: int | None = None,
    ):
        """Bounded retry with a timeout per attempt. Raises StepFailed when exhausted."""
        limit = attempts or self.settings.max_attempts
        record = self.state.node(node)
        failure = StepFailed("INTERNAL_ERROR", node, "unbekannt")
        for number in range(1, limit + 1):
            record.attempts = number
            self.publish()
            if role == "agent":
                self.state.llm_calls += 1
            try:
                return await asyncio.wait_for(factory(), timeout)
            except Exception as exc:
                kind = classify(exc, role)
                message = str(exc) if isinstance(exc, OutputRejected) else type(exc).__name__
                failure = StepFailed(kind, node, message)
                self.last_errors[node] = kind
                decision = "RETRY" if number < limit else "FAIL"
                self.state.record("RETRY", node, f"Versuch {number}/{limit}: {kind} ({message}) -> {decision}")
                if gate and kind == "INVALID_AGENT_OUTPUT":
                    self.state.gates.append(GateResult(gate=gate, decision=decision, reasons=[message]))  # type: ignore[arg-type]
                log_event(
                    "workflow.retry", workflow_id=self.state.workflow_id, node=node,
                    attempt=number, kind=kind, decision=decision,
                )
        raise failure

    # ----- workflow steps --------------------------------------------------------------

    def validate_input(self) -> None:
        state = self.state
        with self.node("input_validation"):
            place, question = state.request.place.strip(), state.request.question.strip()
            problem = input_problem(place, question)
            if problem:
                raise self.stop("FAILED", "INVALID_INPUT", "input_validation", problem)
            state.request.place, state.request.question = place, question
            chosen = state.request.location
            state.record(
                "NODE", "input_validation",
                f"Ort='{place}'; Datenquelle={state.request.provider}"
                + (f"; Ortssuche={chosen.name}/{chosen.country} ({chosen.latitude:.4f}, {chosen.longitude:.4f})" if chosen else ""),
            )

    async def fetch_weather(self) -> None:
        state = self.state
        with self.node("fetch_weather"):
            try:
                self.raw_current = await self.attempt(
                    "fetch_weather", lambda: self.provider.get_current_weather(state.request.place, **near(state.request)),
                    timeout=self.settings.provider_timeout_seconds, role="provider",
                )
            except StepFailed as exc:
                raise self.stop("FAILED", exc.kind, "fetch_weather", "Wetterquelle nicht erreichbar.") from exc
            if self.raw_current.get("status") != "ok":
                state.node("fetch_weather").detail = "Wetterquelle meldet Fehler"
                raise self.stop(
                    "INSUFFICIENT_DATA", "PLACE_NOT_RESOLVED", "fetch_weather",
                    str(self.raw_current.get("message", "Keine Wetterdaten verfügbar.")),
                )
            try:
                location = self.raw_current["location"]
                latitude, longitude = float(location["latitude"]), float(location["longitude"])
                self.raw_forecast = await self.attempt(
                    "fetch_weather", lambda: self.provider.get_forecast(latitude, longitude),
                    timeout=self.settings.provider_timeout_seconds, role="provider",
                )
                if self.raw_forecast.get("status") != "ok":
                    raise ValueError("forecast error")
            except (StepFailed, KeyError, TypeError, ValueError, AttributeError):
                self.raw_forecast = None
                self.forecast_problem = "Prognose nicht verfügbar"
                state.fail("PROVIDER_UNAVAILABLE", "fetch_weather", "Prognose nicht verfügbar; Prognoserisiken bleiben UNKNOWN.")
            state.record(
                "DATA_SOURCE", "fetch_weather",
                f"Provider='{self.provider.name}'; Herkunft={self.provider.origin}",
            )

    def data_quality_gate(self) -> None:
        state = self.state
        with self.node("data_quality_gate"):
            problems: dict[str, str] = {}
            weather = forecast = None
            try:
                weather = workflow.validate_current_weather(self.raw_current or {})
            except (ValidationError, ValueError, TypeError) as exc:
                logger.warning("Current weather rejected: %s", type(exc).__name__)
                problems["current"] = "Aktuelle Wetterdaten fehlen, sind ungültig oder nicht aktuell"
            if self.raw_forecast is not None:
                try:
                    forecast = Forecast.model_validate(self.raw_forecast)
                    ensure_forecast_is_current(forecast)
                except (ValidationError, ValueError, TypeError):
                    forecast = None
                    problems["forecast"] = "Prognose ungültig oder unvollständig"
            elif self.forecast_problem:
                problems["forecast"] = self.forecast_problem
            quality = gates.assess_data_quality(weather, forecast, problems)
            simulated_expected = self.provider.origin == "SIMULATED"
            consistent = (weather is None or weather.simulated == simulated_expected) and (
                forecast is None or forecast.simulated == simulated_expected
            )
            state.weather_data_quality = quality
            state.weather_data, state.forecast = weather, forecast
            gate = gates.data_quality_gate(quality, consistent)
            state.gates.append(gate)
            state.record("GATE", "data_quality_gate", f"{gate.decision}: {'; '.join(gate.reasons)}")
            if gate.decision != "PASS" or weather is None:
                message = "; ".join(gate.reasons) or "Datenqualität unzureichend"
                raise self.stop("INSUFFICIENT_DATA", "INVALID_WEATHER_DATA", "data_quality_gate", message)
            state.simulated = simulated_expected
            state.data_origin = self.provider.origin
            state.weather_data_source = f"{self.provider.name} / {weather.source}"
            state.location = f"{weather.location.name}" + (f", {weather.location.canton}" if weather.location.canton else "")
            state.coordinates = Coordinates(
                latitude=weather.location.latitude, longitude=weather.location.longitude,
                elevation_m=weather.location.elevation_m,
            )
            state.confidence = gates.confidence_cap(quality, state.simulated)
            if forecast:
                state.forecast_summary = summarize_forecast(forecast)
            self._write_facts(weather, forecast)

    def _write_facts(self, weather: workflow.Weather, forecast: Forecast | None) -> None:
        state = self.state
        kind = "SIMULATED" if state.simulated else "FACT"
        source = state.weather_data_source or ""
        state.facts.append(Statement(
            kind=kind, source=source,
            text=f"Aktuell ({weather.current.time}): {weather.current.temperature_2m} °C, Wind {weather.current.wind_speed_10m} km/h in {state.location}.",
        ))
        if weather.location.elevation_m is not None:
            state.facts.append(Statement(kind=kind, source=source, text=f"Ortshöhe: {weather.location.elevation_m:.0f} m ü. M."))
        summary = state.forecast_summary
        if summary:
            state.facts.append(Statement(
                kind=kind, source=source,
                text=(
                    f"24-Stunden-Prognose {summary.window_start_utc} bis {summary.window_end_utc} (UTC): "
                    f"Temperatur {summary.temperature_min_c} bis {summary.temperature_max_c} °C, "
                    f"Niederschlag {summary.precipitation_sum_mm} mm, Böen bis {summary.wind_gust_max_kmh} km/h."
                ),
            ))
        state.assumptions += [
            Statement(kind="ASSUMPTION", text="Schwellen für Hitze, Frost und anhaltenden Wind sind illustrativ und nicht fachlich validiert."),
            Statement(kind="ASSUMPTION", text="Die Böenregel gilt indikativ nur für Orte bis 1000 m (MeteoSchweiz, tiefe und mittlere Lagen)."),
            Statement(kind="ASSUMPTION", text="Empfehlungen können Kunden betreffen (konservative Annahme für die Freigaberegel)."),
        ]
        state.unknowns.append("Versicherungsexposition, Deckung, Schadenhistorie und Schadenvolumen")
        if state.simulated:
            state.warnings.append("SIMULATED DATA: Alle Wetterdaten sind simuliert und haben keinen Bezug zur Realität.")
        if state.weather_data_quality and state.weather_data_quality.status == "PARTIAL":
            state.warnings.append("Datenqualität PARTIAL: " + "; ".join(
                c.detail for c in state.weather_data_quality.checks if not c.passed
            ))

    async def ml_assessment(self) -> None:
        state = self.state
        if self.model is None and not self.settings.ml_model_path:
            self.skip("ml_assessment", "Kein ML-Modell konfiguriert")
            return
        with self.node("ml_assessment") as record:
            try:
                async def predict() -> MLPrediction:
                    model = self.model or await asyncio.to_thread(load_configured_model, self.settings.ml_model_path)
                    self.model = model
                    features = prepare_features(state.weather_data, state.forecast)  # type: ignore[arg-type]
                    return MLPrediction.model_validate((await asyncio.to_thread(model.predict, features)).model_dump())  # type: ignore[union-attr]

                state.ml_prediction = await self.attempt(
                    "ml_assessment", predict, timeout=self.settings.provider_timeout_seconds, role="ml", attempts=1,
                )
                state.record("NODE", "ml_assessment", f"{state.ml_prediction.model_name} {state.ml_prediction.model_version}: {state.ml_prediction.label}")
            except StepFailed as exc:
                record.status, record.detail = "FAILED", "ML-Modell nicht verwendbar; Workflow läuft ohne ML weiter"
                state.warnings.append("ML-Modell fehlgeschlagen; Workflow läuft ohne ML-Ergebnis weiter.")
                state.fail(exc.kind, "ml_assessment", "ML-Modell nicht verwendbar")

    def assess_risk_and_route(self) -> None:
        state = self.state
        with self.node("risk_assessment"):
            state.detected_weather_risks = detect_events(state.weather_data, state.forecast)  # type: ignore[arg-type]
            state.unassessed_events = unevaluated_events()
            state.severe_weather_risk_level = max_level([e.level for e in state.detected_weather_risks])
            for event in state.detected_weather_risks:
                for indicator in event.indicators:
                    if indicator.level == "UNKNOWN":
                        state.unknowns.append(f"{indicator.name}: nicht bewertbar ({indicator.rule})")
            state.unknowns.append(
                "Ereignisse ohne validierte Regel oder Daten: " + ", ".join(state.unassessed_events)
            )
            state.record(
                "NODE", "risk_assessment",
                "; ".join(f"{e.event_type}={e.level}" for e in state.detected_weather_risks)
                + f"; Maximum={state.severe_weather_risk_level}",
            )
        with self.node("risk_router"):
            decision = decide_route(state.severe_weather_risk_level, state.detected_weather_risks, self.settings, self.rules)
            state.routing = decision
            state.human_approval_required = decision.human_approval_required
            state.record(
                "ROUTING", "risk_router",
                f"Pfad={decision.path}; Agents={','.join(decision.agents)}; "
                f"übersprungen={','.join(decision.skipped_agents) or '-'}; "
                f"Freigabe={'ja' if decision.human_approval_required else 'nein'}; {'; '.join(decision.reasons)}",
            )
            log_event(
                "workflow.routing", workflow_id=state.workflow_id, level=decision.level, path=decision.path,
                agents=",".join(decision.agents), human_approval_required=decision.human_approval_required,
            )
        if self.events is not None:
            self.events.routing(state)
        for agent in decision.skipped_agents:
            self.skip(AGENT_NODES[agent], f"Routing: nicht benötigt bei Stufe {decision.level}")
        planned = set(decision.agents)
        if "weather_risk" not in planned:
            self.skip("risk_quality_gate", "Routing: kein Risiko-Agent")
        if not planned & {"insurance", "claims", "prevention"}:
            self.skip("fan_in", "Routing: keine parallelen Impact-Analysen")
        if not planned & {"governance", "devils_advocate"}:
            self.skip("governance_gate", "Routing: keine Governance-Prüfung")

    # ----- agents ----------------------------------------------------------------------

    def _semantic_check(self, name: str, output: Any) -> None:
        state = self.state
        if name == "weather_data":
            gates.check_weather_analysis(output, state.weather_data_quality)  # type: ignore[arg-type]
        elif name == "weather_risk":
            ml_label = state.ml_prediction.label if state.ml_prediction else None
            gates.check_risk_result(output, state.detected_weather_risks, state.confidence, ml_label)
        elif name == "insurance":
            gates.check_insurance_result(output, state.routing.topics if state.routing else [])
        elif name == "claims":
            gates.check_claims_result(output, state.severe_weather_risk_level)

    async def run_agent_node(self, name: str):
        schema = AGENT_SCHEMAS[name]
        payload = build_payload(name, self.state)

        async def call():
            raw = await self.runner(name, payload)
            output = schema.model_validate(raw.model_dump() if isinstance(raw, BaseModel) else raw)
            self._semantic_check(name, output)
            return output

        with self.node(AGENT_NODES[name]):
            return await self.attempt(
                AGENT_NODES[name], call, timeout=self.settings.agent_timeout_seconds, role="agent",
                gate="risk_quality_gate" if name == "weather_risk" else None,
            )

    def _describe(self, name: str, output: Any) -> str:
        if name == "weather_risk":
            return ", ".join(f"{a.event_type}:{a.risk_level}/{a.confidence}" for a in output.assessments)
        return {
            "weather_data": lambda: f"data_status={output.data_status}",
            "insurance": lambda: "Themen=" + ",".join(sorted({i.topic for i in output.impacts})),
            "claims": lambda: f"claims_relevance={output.claims_relevance}; claims_volume=UNKNOWN",
            "prevention": lambda: f"{len(output.measures)} Vorschläge",
            "governance": lambda: f"{len(output.findings)} Befunde; blockierend={sum(f.severity == 'BLOCKING' for f in output.findings)}",
            "devils_advocate": lambda: f"verdict={output.verdict}",
            "orchestrator": lambda: "Zusammenfassung erstellt",
        }[name]()

    def store(self, name: str, output: Any) -> None:
        """The only place where agent output enters the state (after validation)."""
        setattr(self.state, AGENT_FIELDS[name], output)
        if name == "orchestrator":
            self.state.final_summary_source = "AGENT"
        self.publish()
        self.state.record(
            "AGENT_RESULT", name,
            f"{AGENT_LABELS[name]} v{AGENT_VERSION} ({config.DEFAULT_LLM_MODEL}): {self._describe(name, output)}",
        )

    def fallback_summary(self) -> OrchestratorResult:
        state = self.state
        events = ", ".join(f"{e.event_type}={e.level}" for e in state.detected_weather_risks)
        return OrchestratorResult(
            summary=(
                f"Ohne KI-Zusammenfassung: Höchste bewertbare Wetterstufe {state.severe_weather_risk_level} "
                f"({events}). Datenherkunft: {state.data_origin}. Versicherungsrisiko: UNKNOWN."
            ),
            unknowns=["Die KI-Zusammenfassung war nicht verfügbar."],
            analysis_goal=state.request.question or DEFAULT_QUESTION,
            region_context=state.location or "unbekannt",
            contradictions=[],
            uncertainties=state.unknowns[:8] or ["Unsicherheiten siehe Liste der Unbekannten"],
        )

    def received_output(self, name: str, event_output: Any) -> Any:
        """An agent's output as it arrived via ADK event output: validated again, or StepFailed.

        Event outputs are plain JSON. Whatever does not match the agent's schema counts as an
        invalid agent output (no retry: the agent node has already used its attempts).
        """
        node = AGENT_NODES[name]
        if not isinstance(event_output, dict) or event_output.get("agent") != name:
            return StepFailed("INVALID_AGENT_OUTPUT", node, "Kein Ergebnis im ADK-Event erhalten.")
        if event_output.get("status") == "FAILED":
            return StepFailed(str(event_output.get("kind") or "INVALID_AGENT_OUTPUT"),
                              str(event_output.get("node") or node), str(event_output.get("message") or ""))
        try:
            return AGENT_SCHEMAS[name].model_validate(event_output.get("output"))
        except ValidationError:
            return StepFailed("INVALID_AGENT_OUTPUT", node, "Ergebnis im ADK-Event entspricht nicht dem Schema.")

    def apply_stage(self, stage: str, names: list[str], outputs: dict[str, Any]) -> None:
        """Stage node after the ADK fan-in: apply the event outputs in a fixed order, then the gate.

        Optional agents fall back to code; a failed required agent stops the workflow.
        """
        state = self.state
        state.record("NODE", f"stage:{stage}", "Parallel (ADK-Workflow): " + ", ".join(names))
        failed: list[StepFailed] = []
        for name in names:
            result = self.received_output(name, outputs.get(name))
            if isinstance(result, StepFailed):
                if name in OPTIONAL_AGENTS:
                    self.fallbacks.add(name)
                    state.warnings.append(f"{AGENT_LABELS[name]} fehlgeschlagen; Fallback verwendet.")
                    state.fail(result.kind, AGENT_NODES[name], f"Fallback aktiv: {result.message}")
                    if name == "orchestrator":
                        state.final_summary = self.fallback_summary()
                        state.final_summary_source = "CODE_FALLBACK"
                else:
                    failed.append(result)
            else:
                self.store(name, result)
        if failed:
            for failure in failed:
                state.fail(failure.kind, failure.node, f"Pflicht-Agent fehlgeschlagen: {failure.message}")
            state.workflow_status = "FAILED"
            raise WorkflowStop("Pflicht-Agent fehlgeschlagen")
        if stage == "analysis" and "weather_risk" in names:
            self.risk_quality_gate()
        elif stage == "impact":
            self.fan_in(names)
        elif stage == "challenge":
            self.governance_gate()

    def risk_quality_gate(self) -> None:
        with self.node("risk_quality_gate"):
            if self.state.weather_risk_assessment is None:
                return
            gate = GateResult(
                gate="risk_quality_gate", decision="PASS",
                reasons=["Bewertungen entsprechen den Regeln", "Konfidenz innerhalb der Datenqualitätsgrenze"],
            )
            self.state.gates.append(gate)
            self.state.record("GATE", "risk_quality_gate", "PASS")

    def fan_in(self, names: list[str]) -> None:
        with self.node("fan_in") as record:
            done = [n for n in names if getattr(self.state, AGENT_FIELDS[n]) is not None]
            record.detail = f"{len(done)}/{len(names)} Analysen zusammengeführt"
            self.state.record("NODE", "fan_in", record.detail)

    def governance_gate(self) -> None:
        state = self.state
        with self.node("governance_gate"):
            gate = gates.governance_gate(state.governance_findings, state.devil_advocate_findings, state.severe_weather_risk_level)  # type: ignore[arg-type]
            state.gates.append(gate)
            state.record("GATE", "governance_gate", f"{gate.decision}: {'; '.join(gate.reasons)}")
            if gate.decision == "HUMAN_REVIEW":
                state.warnings += gate.reasons
                if state.automation_level >= 2:
                    state.human_approval_required = True  # escalate-only

    async def run_agents(self) -> None:
        """The routed agents as an ADK Workflow graph (fan-out, JoinNode, stage nodes)."""
        planned = set(self.state.routing.agents) if self.state.routing else set()
        if not planned:
            return
        self.state.record("NODE", "adk_workflow", " → ".join(graph_outline(planned)))
        await run_team_workflow(self, planned)

    def finalize(self) -> None:
        state = self.state
        planned = state.routing.agents if state.routing else []
        produced = {n for n in planned if getattr(state, AGENT_FIELDS[n]) is not None}
        with self.node("quality_gate"):
            gate = gates.final_quality_gate(planned, produced, self.fallbacks)
            state.gates.append(gate)
            state.record("GATE", "quality_gate", f"{gate.decision}: {'; '.join(gate.reasons)}")
            if gate.decision == "FAIL":
                raise self.stop("FAILED", "INVALID_AGENT_OUTPUT", "quality_gate", "; ".join(gate.reasons))
        if state.human_approval_required:
            with self.node("human_gate") as record:
                record.status, record.detail = "WAITING", "Wartet auf APPROVE, REJECT oder REQUEST_REANALYSIS"
            state.workflow_status = "WAITING_FOR_HUMAN_APPROVAL"
            state.record("HUMAN", "human_gate", "Freigabe angefordert; es wurden keine externen Aktionen ausgeführt")
        else:
            self.skip("human_gate", "Keine menschliche Freigabe erforderlich")
            state.workflow_status = "COMPLETED"

    async def run(self) -> None:
        state = self.state
        state.llm_model = config.DEFAULT_LLM_MODEL
        state.record(
            "SYSTEM", "workflow:started",
            f"Workflow {state.workflow_version}; Modell={state.llm_model}; Agent-Version={AGENT_VERSION}; "
            f"Automatisierungsstufe={state.automation_level}; max_retries={self.settings.max_retries}; "
            f"output_language={state.request.output_language}",
        )
        log_event(
            "workflow.started", workflow_id=state.workflow_id, place=state.request.place,
            provider=state.request.provider, llm_model=state.llm_model,
            workflow_version=state.workflow_version, agent_version=AGENT_VERSION,
        )
        try:
            self.validate_input()
            await self.fetch_weather()
            self.data_quality_gate()
            await self.ml_assessment()
            self.assess_risk_and_route()
            await self.run_agents()
            self.finalize()
        except WorkflowStop:
            pass

    def finish(self) -> None:
        state = self.state
        for record in state.nodes:
            if record.status == "RUNNING":
                record.status, record.detail = "FAILED", record.detail or "abgebrochen"
            elif record.status == "PENDING":
                record.status, record.detail = "SKIPPED", f"Workflow beendet: {state.workflow_status}"
        self.publish()
        state.finished_at = now_iso()
        state.duration_ms = int((time.perf_counter() - self._started) * 1000)
        state.record(
            "SYSTEM", "workflow:finished",
            f"Status={state.workflow_status}; Stufe={state.severe_weather_risk_level}; Konfidenz={state.confidence}; "
            f"Datenqualität={state.weather_data_quality.status if state.weather_data_quality else 'UNKNOWN'}; "
            f"LLM-Aufrufe={state.llm_calls}; Dauer={state.duration_ms} ms",
        )
        log_event(
            "workflow.finished", workflow_id=state.workflow_id, status=state.workflow_status,
            level=state.severe_weather_risk_level, confidence=state.confidence,
            data_quality=state.weather_data_quality.status if state.weather_data_quality else "UNKNOWN",
            llm_calls=state.llm_calls, duration_ms=state.duration_ms, errors=len(state.errors),
        )


async def analyze_team(
    state: WeatherRiskWorkflowState,
    provider: WeatherProvider | None = None,
    *,
    settings: Settings | None = None,
    model=None,
    runner: Runner | None = None,
    rules: RoutingRules = DEFAULT_RULES,
    events: EventStream | None = None,
) -> WeatherRiskWorkflowState:
    """Run the whole workflow. Always returns a state; it never raises for expected failures.

    ``events`` optionally receives the live view of the run (chat); it cannot change the run.
    """
    settings = settings or load_settings()
    provider = provider or create_provider(state.request.provider, state.request.scenario)
    engine = Engine(state, provider, settings, model, runner or run_agent, rules, events)
    try:
        async with asyncio.timeout(settings.workflow_timeout_seconds):
            await engine.run()
    except TimeoutError:
        state.workflow_status = "FAILED"
        state.fail("WORKFLOW_TIMEOUT", "workflow", f"Zeitlimit von {settings.workflow_timeout_seconds:g} s überschritten.")
    except Exception:
        logger.exception("Unexpected weather-risk workflow error")
        state.workflow_status = "FAILED"
        state.fail("INTERNAL_ERROR", "workflow", "Interner Workflowfehler.")
    engine.finish()
    return state


def apply_human_decision(
    state: WeatherRiskWorkflowState, action: str, comment: str = "", ui_language: str | None = None,
) -> WeatherRiskWorkflowState:
    """Record a person's decision. Only a workflow waiting for approval can be decided.

    The decision triggers no external action: APPROVE ends the workflow, REJECT discards the
    proposals, REQUEST_REANALYSIS only marks the workflow; a new run is started separately.
    """
    if state.workflow_status != "WAITING_FOR_HUMAN_APPROVAL":
        raise ValueError("Workflow is not waiting for approval")
    status = {"APPROVE": "APPROVED", "REJECT": "REJECTED", "REQUEST_REANALYSIS": "REANALYSIS_REQUESTED"}[action]
    comment = comment.strip()
    state.human_decisions.append(
        HumanDecision(action=action, comment=comment, ui_language=ui_language)  # type: ignore[arg-type]
    )
    state.workflow_status = status  # type: ignore[assignment]
    record = state.node("human_gate")
    record.status, record.ended_at, record.detail = "COMPLETED", now_iso(), f"Entscheidung: {action}"
    record.duration_ms = None  # waiting time of a person is not a processing duration
    state.record(
        "HUMAN", "human_decision",
        f"{action}; Workflow={state.workflow_id}; Kommentar={comment or '-'} (keine Identität erfasst); "
        f"ui_language={ui_language or '-'}; es wurde keine externe Aktion ausgeführt",
    )
    state.version += 1
    # The comment itself is not logged: logs carry no free text a person typed.
    log_event(
        "workflow.human_decision", workflow_id=state.workflow_id, action=action, status=status,
        has_comment=bool(comment),
    )
    return state
