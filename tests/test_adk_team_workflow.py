"""The agent team runs as an ADK 2.x ``Workflow`` graph (START, FunctionNode, JoinNode).

No LLM and no weather API: agents are ``FakeRunner``, the weather data is SIMULATED.
"""

import asyncio
import inspect

from google.adk.workflow import START, FunctionNode, JoinNode, Workflow

from app.weather_risk import adk_team_workflow as graph
from app.weather_risk import team
from app.weather_risk.agents import AGENTS
from app.weather_risk.routing import ALL_AGENTS
from tests.test_weather_risk_team import FakeRunner, run_scenario, statuses


def _flatten(edge):
    for item in edge:
        if isinstance(item, tuple):
            yield from _flatten(item)
        else:
            yield item


def test_graph_uses_adk_building_blocks_for_every_stage():
    workflow = graph.build_team_workflow(object(), ALL_AGENTS)
    assert isinstance(workflow, Workflow)
    (chain,) = workflow.edges
    assert chain[0] is START
    assert isinstance(chain[1], tuple) and [n.name for n in chain[1]] == ["agent_weather_data", "agent_weather_risk"]
    nodes = list(_flatten(chain))
    joins = [n.name for n in nodes if isinstance(n, JoinNode)]
    assert joins == ["join_analysis", "join_impact"]  # stages with one agent need no join
    functions = [n.name for n in nodes if isinstance(n, FunctionNode)]
    assert functions == [
        "agent_weather_data", "agent_weather_risk", "stage_analysis",
        "agent_insurance", "agent_claims", "agent_prevention", "stage_impact",
        "agent_governance", "stage_review", "agent_devils_advocate", "stage_challenge",
        "agent_orchestrator", "stage_synthesis",
    ]


def test_graph_contains_only_the_routed_agents():
    assert graph.graph_outline(["weather_data", "orchestrator"]) == [
        "START", "agent_weather_data", "stage_analysis", "agent_orchestrator", "stage_synthesis"]
    assert graph.planned_stages({"insurance", "prevention"}) == [("impact", ["insurance", "prevention"])]


def test_run_records_the_graph_and_runs_the_stage_in_parallel():
    result, runner = run_scenario("heat_high", runner=FakeRunner(delay=0.05))
    entry = [a for a in result.audit if a.action == "adk_workflow"][0]
    assert entry.detail.startswith("START → (agent_weather_data ‖ agent_weather_risk) → join_analysis")
    assert runner.peak >= 3  # ADK fan-out: the three impact agents at the same time
    assert statuses(result)["fan_in"] == "COMPLETED"


def test_results_enter_the_state_in_stage_order_whatever_finishes_first():
    class Reversed(FakeRunner):
        async def __call__(self, name, payload):
            await asyncio.sleep({"insurance": 0.15, "claims": 0.1, "prevention": 0.0}.get(name, 0))
            return await super().__call__(name, payload)

    result, runner = run_scenario("heat_high", runner=Reversed())
    assert runner.calls.index("prevention") < runner.calls.index("insurance")  # finished first
    stored = [a.action for a in result.audit if a.category == "AGENT_RESULT"]
    assert stored[2:5] == ["insurance", "claims", "prevention"]  # applied in the fixed order


def test_failed_required_agent_stops_the_graph_at_its_stage():
    result, _ = run_scenario("heat_high", runner=FakeRunner(behaviors={"claims": KeyError("boom")}))
    # an agent error is retried, then the required agent fails and the graph stops at its stage
    assert result.workflow_status == "FAILED"
    assert result.errors[-1].message.startswith("Pflicht-Agent fehlgeschlagen")
    assert statuses(result)["governance_review"] == "SKIPPED"  # later stages never started
    assert not any(node.status in ("RUNNING", "PENDING") for node in result.nodes)


def test_unexpected_error_in_a_stage_node_reaches_analyze_team(monkeypatch):
    def broken(self, names):
        raise RuntimeError("bug")

    monkeypatch.setattr(team.Engine, "fan_in", broken)
    result, _ = run_scenario("heat_high")
    assert result.workflow_status == "FAILED" and result.errors[-1].kind == "INTERNAL_ERROR"
    assert not any(node.status in ("RUNNING", "PENDING") for node in result.nodes)


def test_agents_have_a_meaningful_description():
    for spec in AGENTS.values():
        label, _, text = spec.agent.description.partition(": ")
        assert label == spec.label and len(text) > 20


def test_agent_outputs_travel_as_adk_event_outputs(monkeypatch):
    seen: dict[str, object] = {}
    original = team.Engine.apply_stage

    def spy(self, stage, names, outputs):
        seen[stage] = outputs
        return original(self, stage, names, outputs)

    monkeypatch.setattr(team.Engine, "apply_stage", spy)
    result, _ = run_scenario("heat_high")
    impact = seen["impact"]
    assert list(impact) == ["insurance", "claims", "prevention"]
    for name, event_output in impact.items():
        assert event_output["agent"] == name and event_output["status"] == "OK"
        assert isinstance(event_output["output"], dict)  # plain JSON in the event, no Python object
    # what arrived in the event is exactly what entered the state (after re-validation)
    assert result.insurance_impacts.model_dump(mode="json") == impact["insurance"]["output"]
    assert result.workflow_status != "FAILED"


def test_stage_inputs_from_join_and_from_a_single_agent():
    assert graph.stage_inputs(["governance"], {"agent": "governance"}) == {"governance": {"agent": "governance"}}
    joined = {"agent_claims": {"c": 1}, "agent_insurance": {"i": 1}}
    assert graph.stage_inputs(["insurance", "claims", "prevention"], joined) == {
        "insurance": {"i": 1}, "claims": {"c": 1}, "prevention": None}


def test_tampered_event_output_is_rejected_before_the_state(monkeypatch):
    original = graph.stage_inputs

    def tamper(names, node_input):
        outputs = original(names, node_input)
        if "claims" in outputs:
            outputs["claims"] = {**outputs["claims"], "output": {"unexpected": True}}
        return outputs

    monkeypatch.setattr(graph, "stage_inputs", tamper)
    result, _ = run_scenario("heat_high")
    assert result.claims_impacts is None  # never stored
    assert result.workflow_status == "FAILED"
    assert any(e.kind == "INVALID_AGENT_OUTPUT" and "ADK-Event" in e.message for e in result.errors)


def test_failure_of_an_optional_agent_arrives_as_event_output_and_uses_the_fallback():
    result, _ = run_scenario("heat_high", runner=FakeRunner(behaviors={"orchestrator": KeyError("boom")}))
    assert result.final_summary_source == "CODE_FALLBACK"
    assert any(e.message.startswith("Fallback aktiv") for e in result.errors)


def test_no_side_channel_between_the_nodes():
    # the nodes hand results over only via ADK event output, not via a shared engine dict
    source = inspect.getsource(graph) + inspect.getsource(team.Engine)
    assert "stage_results" not in source
