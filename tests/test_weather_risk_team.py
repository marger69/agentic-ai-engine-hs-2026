"""Control-flow tests of the weather risk workflow. No LLM and no weather API are called."""

import asyncio
import time

import pytest

from app.weather_risk import team
from app.weather_risk.outputs import (
    ClaimsImpactResult, DevilsAdvocateResult, EventAssessment, GovernanceFinding, GovernanceResult,
    ImpactItem, InsuranceImpactResult, Measure, OrchestratorResult, PreventionResult,
    WeatherAnalysisResult, WeatherRiskResult,
)
from app.weather_risk.settings import Settings
from app.weather_risk.simulated import SimulatedWeatherProvider
from app.weather_risk.state import RequestInfo

SETTINGS = Settings(
    max_retries=1, provider_timeout_seconds=5, agent_timeout_seconds=5, workflow_timeout_seconds=30
)


# Fixed texts of the fake LLM in the four output languages (no real LLM in tests).
FAKE_TEXTS = {
    "de": ("Zusammenfassung des Agents.", "Versicherungsexposition"),
    "en": ("Summary of the agent.", "Insurance exposure"),
    "fr": ("Résumé de l'agent.", "Exposition d'assurance"),
    "ja": ("エージェントの要約です。", "保険のエクスポージャーは不明です。"),
}


def valid_output(name, payload):
    output = _valid_output(name, payload)
    summary, unknown = FAKE_TEXTS[payload.get("output_language", "de")]
    return output.model_copy(update={"summary": summary, "unknowns": [unknown]})


def _valid_output(name, payload):
    unknowns = ["Versicherungsexposition"]
    if name == "weather_data":
        status = {"GOOD": "SUFFICIENT", "PARTIAL": "PARTIAL", "INSUFFICIENT": "UNKNOWN"}[payload["data_quality"]]
        return WeatherAnalysisResult(
            summary="Einordnung der Wetterdaten.", unknowns=unknowns, data_status=status,
            relevant_parameters=["Temperatur"], notable_conditions=[],
        )
    if name == "weather_risk":
        assessments = [
            EventAssessment(
                event_type=event["event_type"], risk_level=event["level"],
                confidence=payload["max_allowed_confidence"], evidence=["Wert aus den Fakten"],
                reasoning_summary="Regelbasierte Stufe erklärt.", unknowns=[],
                requires_escalation=event["level"] in ("HIGH", "SEVERE"),
            )
            for event in payload["events"] if event["level"] != "UNKNOWN"
        ]
        return WeatherRiskResult(
            summary="Erklärung der Regelbewertung.", unknowns=unknowns, location=payload["location"],
            time_period=payload["time_period"], assessments=assessments,
            ml_label_reported=(payload["ml_prediction"] or {}).get("label", ""),
        )
    if name == "insurance":
        return InsuranceImpactResult(
            summary="Mögliche Relevanz als Hypothese.", unknowns=unknowns,
            impacts=[
                ImpactItem(
                    topic=item["topic"], asset_class=item["allowed_asset_classes"][0],
                    description="Mögliche Relevanz.", possible_relevance="POSSIBLE", statement_kind="INFERENCE",
                )
                for item in payload["topics"]
            ],
        )
    if name == "claims":
        level = {"SEVERE": "HIGH"}.get(payload["severe_weather_risk_level"], payload["severe_weather_risk_level"])
        return ClaimsImpactResult(
            summary="Mögliche Relevanz für das Schadenmanagement.", unknowns=unknowns,
            claims_relevance=level, claims_volume="UNKNOWN", claim_categories=["Sturm"],
            preparation_areas=["Schadenmanagement"], required_information=["Betriebsdaten"],
        )
    if name == "prevention":
        return PreventionResult(
            summary="Allgemeine Vorbereitung.", unknowns=unknowns,
            measures=[Measure(category="GENERAL_PREVENTION", description="Allgemeine Hinweise vorbereiten.")],
        )
    if name == "governance":
        return GovernanceResult(
            summary="Kontrolle der Datenbasis.", unknowns=unknowns, human_oversight_required=True,
            findings=[GovernanceFinding(area="HUMAN_OVERSIGHT", severity="INFO", description="Mensch entscheidet.")],
        )
    if name == "devils_advocate":
        return DevilsAdvocateResult(
            summary="Gegenprüfung.", unknowns=unknowns, verdict="MONITOR_SITUATION", data_sufficient=True,
            risk_justified=True, risk_possibly_overstated=False, contradictions=[], challenges=["Daten sind modelliert."],
        )
    return OrchestratorResult(
        summary="Zusammenfassung.", unknowns=unknowns, analysis_goal="Risikoanalyse",
        region_context=payload["location"], contradictions=[], uncertainties=["Exposition unbekannt"],
    )


class FakeRunner:
    """Valid structured outputs; failures, delays and invalid outputs are injectable per agent."""

    def __init__(self, delay=0.0, behaviors=None):
        self.delay, self.behaviors = delay, behaviors or {}
        self.calls: list[str] = []
        self.payloads: dict[str, dict] = {}
        self.running = self.peak = 0

    async def __call__(self, name, payload):
        self.calls.append(name)
        self.payloads[name] = payload
        self.running += 1
        self.peak = max(self.peak, self.running)
        try:
            await asyncio.sleep(self.delay)
            behavior = self.behaviors.get(name)
            if callable(behavior):
                behavior = behavior(self.calls.count(name))
            if isinstance(behavior, BaseException):
                raise behavior
            return behavior if behavior is not None else valid_output(name, payload)
        finally:
            self.running -= 1


def run_scenario(scenario, runner=None, settings=SETTINGS, place="Bern", provider=None, **kwargs):
    state = team.create_state(RequestInfo(place=place, provider="simulated", scenario=scenario), settings)
    runner = runner or FakeRunner()
    provider = provider or SimulatedWeatherProvider(scenario)
    result = asyncio.run(team.analyze_team(state, provider, settings=settings, runner=runner, **kwargs))
    return result, runner


def statuses(state):
    return {node.name: node.status for node in state.nodes}


# ---- TEST 1: no weather data -> controlled stop ---------------------------------------


class StubProvider:
    name = "stub"
    origin = "SIMULATED"

    def __init__(self, current=None, forecast=None, error=None):
        self._current, self._forecast, self._error, self.calls = current, forecast, error, 0

    async def get_current_weather(self, place):
        self.calls += 1
        if self._error:
            raise self._error
        return self._current

    async def get_forecast(self, latitude, longitude):
        return self._forecast

    async def get_historical_weather(self, latitude, longitude, day):
        return {"status": "error", "code": "not_supported", "message": "n/a"}


async def simulated_pair(scenario="calm"):
    provider = SimulatedWeatherProvider(scenario)
    current = await provider.get_current_weather("Bern")
    return current, await provider.get_forecast(1, 1)


def test_unknown_place_stops_without_agents():
    result, runner = run_scenario("calm", place="Atlantis")
    assert result.workflow_status == "INSUFFICIENT_DATA"
    assert runner.calls == []
    assert result.errors[0].kind == "PLACE_NOT_RESOLVED"
    assert statuses(result)["fetch_weather"] == "FAILED"
    assert statuses(result)["weather_analysis"] == "SKIPPED"
    assert result.severe_weather_risk_level == "UNKNOWN" and result.detected_weather_risks == []


def test_provider_failure_is_retried_then_stops():
    provider = StubProvider(error=ConnectionError("down"))
    result, runner = run_scenario("calm", provider=provider)
    assert result.workflow_status == "FAILED"
    assert provider.calls == SETTINGS.max_attempts == 2
    assert result.errors[0].kind == "PROVIDER_UNAVAILABLE"
    assert [e.detail.rsplit("-> ", 1)[1] for e in result.audit if e.category == "RETRY"] == ["RETRY", "FAIL"]
    assert runner.calls == []


@pytest.mark.parametrize("problem", ["stale", "missing_value", "wrong_units", "mismatched_simulation_flag"])
def test_invalid_weather_data_fails_quality_gate(problem):
    current, prediction = asyncio.run(simulated_pair())
    if problem == "stale":
        current["current"]["time"] = "2020-01-01T00:00"
    elif problem == "missing_value":
        del current["current"]["temperature_2m"]
    elif problem == "wrong_units":
        current["units"]["wind_speed_10m"] = "mph"
    else:
        current["simulated"], current["data_type"] = False, "modelled current conditions"
    result, runner = run_scenario("calm", provider=StubProvider(current, prediction))
    assert result.workflow_status == "INSUFFICIENT_DATA"
    assert result.gates[0].gate == "data_quality_gate" and result.gates[0].decision == "FAIL"
    assert runner.calls == []


def test_missing_forecast_is_partial_not_a_stop():
    current, _ = asyncio.run(simulated_pair())
    result, runner = run_scenario(
        "calm", provider=StubProvider(current, {"status": "error", "message": "offline"})
    )
    assert result.workflow_status == "COMPLETED"
    assert result.weather_data_quality.status == "PARTIAL"
    assert result.confidence == "LOW"
    assert any(i.name == "FORECAST_GUST" and i.level == "UNKNOWN" for e in result.detected_weather_risks for i in e.indicators)
    assert any(error.kind == "PROVIDER_UNAVAILABLE" for error in result.errors)


# ---- TEST 2-5: risk routing ----------------------------------------------------------


def test_low_risk_runs_no_impact_agents():
    result, runner = run_scenario("calm")
    assert runner.calls == ["weather_data"]
    assert result.severe_weather_risk_level == "LOW"
    assert result.routing.path == "INFORMATION"
    assert result.workflow_status == "COMPLETED" and not result.human_approval_required
    assert statuses(result)["insurance_impact"] == "SKIPPED"
    assert statuses(result)["human_gate"] == "SKIPPED"
    assert result.llm_calls == 1


def test_moderate_risk_runs_insurance_and_prevention_only():
    result, runner = run_scenario("heat_moderate")
    assert result.severe_weather_risk_level == "MODERATE"
    assert set(runner.calls) == {"weather_data", "weather_risk", "insurance", "prevention", "orchestrator"}
    assert result.insurance_impacts is not None and result.claims_impacts is None
    assert statuses(result)["claims_impact"] == statuses(result)["governance_review"] == "SKIPPED"
    assert [p.topic for p in result.routing.topics] == ["personal_and_operational_impact"]
    assert result.workflow_status == "COMPLETED"


def test_high_risk_runs_impact_agents_in_parallel_then_review():
    runner = FakeRunner(delay=0.05)
    result, runner = run_scenario("heat_high", runner=runner)
    assert result.severe_weather_risk_level == "HIGH"
    assert runner.peak >= 3
    impact = {"insurance", "claims", "prevention"}
    assert set(runner.calls[2:5]) == impact
    assert runner.calls[5:] == ["governance", "devils_advocate", "orchestrator"]
    assert statuses(result)["fan_in"] == "COMPLETED"
    assert result.workflow_status == "WAITING_FOR_HUMAN_APPROVAL"


def test_severe_risk_runs_everything_and_waits_for_human():
    result, runner = run_scenario("storm_severe")
    assert result.severe_weather_risk_level == "SEVERE"
    assert set(runner.calls) == set(team.AGENT_NODES)
    assert result.workflow_status == "WAITING_FOR_HUMAN_APPROVAL" and result.human_approval_required
    assert statuses(result)["human_gate"] == "WAITING"
    assert [g.decision for g in result.gates if g.gate == "quality_gate"] == ["PASS"]
    assert result.insurance_risk == "UNKNOWN"
    assert result.claims_impacts.claims_volume == "UNKNOWN"


# ---- TEST 6: agent failure, retry, fallback, timeouts ---------------------------------


def test_agent_failure_is_retried_and_recovers():
    runner = FakeRunner(behaviors={"insurance": lambda call: ConnectionError("llm down") if call == 1 else None})
    result, runner = run_scenario("heat_moderate", runner=runner)
    assert result.workflow_status == "COMPLETED"
    assert runner.calls.count("insurance") == 2
    retry = [e for e in result.audit if e.category == "RETRY"]
    assert len(retry) == 1 and "LLM_UNAVAILABLE" in retry[0].detail and retry[0].detail.endswith("RETRY")
    assert result.node("insurance_impact").attempts == 2


def test_required_agent_failure_stops_workflow_controlled():
    runner = FakeRunner(behaviors={"claims": ConnectionError("llm down")})
    result, runner = run_scenario("heat_high", runner=runner)
    assert result.workflow_status == "FAILED"
    assert runner.calls.count("claims") == 2
    assert any(e.kind == "LLM_UNAVAILABLE" and e.node == "claims_impact" for e in result.errors)
    assert "governance" not in runner.calls
    assert statuses(result)["governance_review"] == "SKIPPED"
    assert statuses(result)["claims_impact"] == "FAILED"


def test_orchestrator_failure_uses_code_fallback():
    runner = FakeRunner(behaviors={"orchestrator": ConnectionError("llm down")})
    result, runner = run_scenario("storm_severe", runner=runner)
    assert result.workflow_status == "WAITING_FOR_HUMAN_APPROVAL"
    assert result.final_summary_source == "CODE_FALLBACK"
    assert "Ohne KI" in result.final_summary.summary
    assert any("Fallback" in w for w in result.warnings)
    assert [g.decision for g in result.gates if g.gate == "quality_gate"] == ["PASS"]


def test_weather_data_agent_failure_uses_fallback_on_low_path():
    runner = FakeRunner(behaviors={"weather_data": ConnectionError("llm down")})
    result, _ = run_scenario("calm", runner=runner)
    assert result.workflow_status == "COMPLETED" and result.weather_analysis is None
    assert result.warnings and result.errors[0].kind == "LLM_UNAVAILABLE"


def test_agent_timeout_is_bounded_and_classified():
    settings = Settings(max_retries=1, agent_timeout_seconds=0.02, workflow_timeout_seconds=30)

    async def slow(name, payload):
        if name == "weather_risk":
            await asyncio.sleep(1)
        return valid_output(name, payload)

    result, _ = run_scenario("heat_moderate", runner=slow, settings=settings)
    assert result.workflow_status == "FAILED"
    assert any(e.kind == "AGENT_TIMEOUT" and e.node == "weather_risk_agent" for e in result.errors)
    assert result.node("weather_risk_agent").attempts == 2


def test_workflow_timeout_ends_controlled():
    settings = Settings(max_retries=3, agent_timeout_seconds=30, workflow_timeout_seconds=5)

    async def never_ends(name, payload):
        await asyncio.sleep(60)

    state = team.create_state(RequestInfo(place="Bern", provider="simulated", scenario="calm"), settings)
    started = time.monotonic()
    # 0.2 s is below the settings validation range, but a Settings object can be built directly in tests.
    quick = Settings(max_retries=3, agent_timeout_seconds=30, workflow_timeout_seconds=0.2)
    result = asyncio.run(team.analyze_team(state, SimulatedWeatherProvider("calm"), settings=quick, runner=never_ends))
    assert time.monotonic() - started < 5
    assert result.workflow_status == "FAILED"
    assert result.errors[-1].kind == "WORKFLOW_TIMEOUT"
    assert not any(node.status in ("RUNNING", "PENDING") for node in result.nodes)
    assert settings.workflow_timeout_seconds == 5


# ---- TEST 7: invalid agent output ----------------------------------------------------


def test_schema_invalid_output_is_retried_then_fails_validation():
    runner = FakeRunner(behaviors={"weather_data": {"summary": "", "unknowns": []}})
    result, runner = run_scenario("heat_moderate", runner=runner)
    assert runner.calls.count("weather_data") == 2
    assert result.weather_analysis is None  # never stored
    assert [e.kind for e in result.errors][0] == "INVALID_AGENT_OUTPUT"
    assert result.workflow_status == "COMPLETED"  # weather_data has a defined fallback


def test_impact_outside_planned_topic_is_rejected_and_stops():
    def wrong_asset(call):
        output = valid_output("insurance", runner.payloads["insurance"])
        output.impacts[0].asset_class = "VEHICLES"  # not an asset class of the planned topic
        return output

    runner = FakeRunner(behaviors={"insurance": wrong_asset})
    result, runner = run_scenario("heat_moderate", runner=runner)
    assert result.workflow_status == "FAILED"
    assert result.insurance_impacts is None
    assert runner.calls.count("insurance") == 2
    assert any(e.kind == "INVALID_AGENT_OUTPUT" and "Asset class" in e.message for e in result.errors) or any(
        "Asset class" in e.detail for e in result.audit if e.category == "RETRY"
    )


def test_agent_cannot_change_rule_based_level():
    def wrong_level(call):
        output = valid_output("weather_risk", runner.payloads["weather_risk"])
        output.assessments = [
            a.model_copy(update={"risk_level": "LOW", "requires_escalation": False}) for a in output.assessments
        ]
        return output

    runner = FakeRunner(behaviors={"weather_risk": wrong_level})
    result, runner = run_scenario("heat_high", runner=runner)
    assert result.workflow_status == "FAILED"
    assert result.weather_risk_assessment is None
    assert result.severe_weather_risk_level == "HIGH"  # the code-computed level is untouched
    assert [g.decision for g in result.gates if g.gate == "risk_quality_gate"] == ["RETRY", "FAIL"]


def test_invented_numbers_and_measured_claims_are_rejected():
    from pydantic import ValidationError

    base = dict(unknowns=["x"])
    with pytest.raises(ValidationError):
        PreventionResult(summary="Erwarteter Schaden: CHF 2 Mio.", measures=[Measure(category="GENERAL_PREVENTION", description="a")], **base)
    with pytest.raises(ValidationError):
        PreventionResult(summary="Mit 80 % Wahrscheinlichkeit.", measures=[Measure(category="GENERAL_PREVENTION", description="a")], **base)
    with pytest.raises(ValidationError):
        WeatherAnalysisResult(summary="Es liegen gemessene Daten vor.", data_status="PARTIAL", relevant_parameters=[], notable_conditions=[], **base)
    WeatherAnalysisResult(summary="Es liegen keine gemessenen Daten vor.", data_status="PARTIAL", relevant_parameters=[], notable_conditions=[], **base)


# ---- TEST 8: multiple simultaneous events --------------------------------------------


def test_multiple_events_are_branched_and_topics_bundled():
    result, runner = run_scenario("winter_storm")
    levels = {e.event_type: e.level for e in result.detected_weather_risks}
    assert levels == {"HEAT": "LOW", "FROST": "MODERATE", "STORM": "HIGH"}
    topics = {plan.topic: plan.events for plan in result.routing.topics}
    # building_impact is needed by FROST and STORM but analysed once
    assert topics == {
        "building_impact": ["FROST", "STORM"],
        "personal_and_operational_impact": ["FROST"],
        "infrastructure_impact": ["STORM"],
    }
    assert [i.topic for i in result.insurance_impacts.impacts].count("building_impact") == 1
    assert result.severe_weather_risk_level == "HIGH"


# ---- TEST 9 / 10: human approval -----------------------------------------------------


@pytest.mark.parametrize(
    ("action", "status"),
    [("APPROVE", "APPROVED"), ("REJECT", "REJECTED"), ("REQUEST_REANALYSIS", "REANALYSIS_REQUESTED")],
)
def test_human_decision_completes_workflow_controlled(action, status):
    result, runner = run_scenario("storm_severe")
    calls = len(runner.calls)
    team.apply_human_decision(result, action)
    assert result.workflow_status == status
    assert result.node("human_gate").status == "COMPLETED"
    assert result.human_decisions[0].action == action and result.version == 2
    assert "keine Identität" in result.human_decisions[0].note
    assert len(runner.calls) == calls  # a decision triggers no further analysis or action
    with pytest.raises(ValueError):
        team.apply_human_decision(result, "APPROVE")  # decisions are final


def test_governance_can_only_escalate_to_human_review():
    from app.weather_risk import gates

    escalating = lambda call: GovernanceResult(  # noqa: E731
        summary="Blocker.", unknowns=["x"], human_oversight_required=True,
        findings=[GovernanceFinding(area="PRIVACY", severity="BLOCKING", description="Datenschutz klären.")],
    )
    low_settings = Settings(
        max_retries=1, agent_timeout_seconds=5, workflow_timeout_seconds=30, recommendations_affect_customers=False,
    )
    result, _ = run_scenario("heat_high", runner=FakeRunner(behaviors={"governance": escalating}), settings=low_settings)
    assert not result.routing.human_approval_required
    assert [g.decision for g in result.gates if g.gate == "governance_gate"] == ["HUMAN_REVIEW"]
    assert result.human_approval_required and result.workflow_status == "WAITING_FOR_HUMAN_APPROVAL"
    assert gates.devils_advocate_conflicts(valid_output("devils_advocate", {}).model_copy(update={"verdict": "NO_ACTION_REQUIRED"}), "SEVERE")


# ---- Configuration, observability, simulation labelling -------------------------------


def test_automation_levels_limit_agents():
    for level, expected in ((0, {"weather_data"}), (1, {"weather_data", "weather_risk", "insurance", "claims", "governance", "devils_advocate", "orchestrator"})):
        settings = Settings(max_retries=1, agent_timeout_seconds=5, workflow_timeout_seconds=30, automation_level=level)
        result, runner = run_scenario("storm_severe", settings=settings)
        assert set(runner.calls) == expected
        assert result.workflow_status == "COMPLETED" and not result.human_approval_required


def test_simulated_data_is_labelled_everywhere():
    result, runner = run_scenario("storm_severe")
    assert result.simulated and result.data_origin == "SIMULATED"
    assert "SIMULATED DATA" in result.weather_data_source
    assert any("SIMULATED DATA" in warning for warning in result.warnings)
    assert all(fact.kind == "SIMULATED" for fact in result.facts)
    assert result.confidence == "LOW"  # simulated data never gives more than LOW confidence
    assert all(payload["data_origin"] == "SIMULATED" for payload in runner.payloads.values())


def test_agents_receive_only_what_they_need():
    _, runner = run_scenario("storm_severe")
    assert "results" not in runner.payloads["insurance"] and "results" not in runner.payloads["weather_data"]
    assert "forecast_summary" in runner.payloads["weather_data"]
    assert "events" not in runner.payloads["weather_data"]
    assert set(runner.payloads["governance"]["results"]) == {"weather_data", "weather_risk", "insurance", "claims", "prevention"}
    assert "governance" in runner.payloads["devils_advocate"]["results"]


def test_audit_trail_and_observability_fields():
    result, _ = run_scenario("storm_severe")
    categories = {event.category for event in result.audit}
    assert {"SYSTEM", "DATA_SOURCE", "NODE", "ROUTING", "GATE", "AGENT_RESULT", "HUMAN"} <= categories
    start = next(e for e in result.audit if e.action == "workflow:started")
    assert result.llm_model in start.detail and "Agent-Version" in start.detail
    assert result.duration_ms is not None and result.finished_at and result.analysis_timestamp
    agent_nodes = [n for n in result.nodes if n.kind == "AGENT" and n.status == "COMPLETED"]
    assert len(agent_nodes) == 8 and all(n.duration_ms is not None and n.attempts == 1 for n in agent_nodes)
    assert next(e for e in result.audit if e.action == "workflow:finished").detail.startswith("Status=WAITING")
    assert "token" not in result.model_dump_json().lower()
