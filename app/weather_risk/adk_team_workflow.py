"""The agent phase of the Weather Risk Intelligence Team as an ADK 2.x ``Workflow`` graph.

CODE CONTROLS THE WORKFLOW. AI AGENTS PERFORM SPECIALISED REASONING.

The routing decision (``routing.decide_route``) says which agents run. From it this module
builds one ADK graph per run with the ADK workflow building blocks:

* ``START``: entry of the graph.
* ``FunctionNode`` per agent (``agent_<name>``): one agent call with the team's own retry,
  timeout, schema and semantic checks (``Engine.run_agent_node``). Its validated output is the
  node's return value and travels as ADK event output (``Event.output``) to the next node.
* Fan-out: a tuple of nodes in an edge, e.g. ``(agent_insurance, agent_claims, ...)`` – ADK
  runs them in parallel.
* ``JoinNode`` (``join_<stage>``): fan-in – waits for every agent of the stage and passes
  their outputs on as one dict ``{agent_<name>: output}``.
* ``FunctionNode`` per stage (``stage_<stage>``): receives the outputs as ``node_input``,
  validates them again against the agent's schema, applies them in a fixed order, uses
  fallbacks for optional agents, stops on a failed required agent and runs the stage's gate
  (risk quality gate, fan-in, governance gate).

Edges: ``START → agents of stage 1 → join → stage_1 → agents of stage 2 → join → stage_2 …``.
A stage with one agent needs no join. Stages without planned agents are not in the graph.

Data passing (ADK input/output propagation): an agent node returns
``{"agent", "status": "OK", "output": <JSON of the validated model>}`` or
``{"agent", "status": "FAILED", "kind", "node", "message"}``. ADK carries this as event output;
there is no side channel between the nodes. The JoinNode orders its dict by finishing time,
so the stage node applies the results in the fixed stage order. Event outputs are plain JSON,
so the stage node validates them again (``AGENT_SCHEMAS``) before ``Engine.store`` – still the
only way agent output enters the workflow state.

Why the team's own retry and not ADK's ``RetryConfig``: every attempt is written to the
state, the audit and the chat view, and a rejected output counts for the quality gate.
The graph runs in ``InMemoryRunner`` (no state outside the process).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from google.adk.runners import InMemoryRunner
from google.adk.workflow import START, FunctionNode, JoinNode, Workflow
from google.genai import types

from app.weather_risk.routing import STAGES

if TYPE_CHECKING:  # pragma: no cover
    from app.weather_risk.team import Engine

APP_NAME = "weather_risk_team"


def planned_stages(planned: set[str] | list[str]) -> list[tuple[str, list[str]]]:
    """The stages that have at least one planned agent, agents in the fixed stage order."""
    chosen = set(planned)
    return [(stage, [name for name in names if name in chosen]) for stage, names in STAGES
            if any(name in chosen for name in names)]


def node_name(name: str) -> str:
    return f"agent_{name}"


def _agent_node(engine: Engine, name: str) -> FunctionNode:
    async def run_agent(node_input: Any = None) -> dict:
        # StepFailed becomes a FAILED output (fallback or stop is decided by the stage node);
        # any other error ends the graph run and reaches analyze_team.
        from app.weather_risk.team import StepFailed

        try:
            output = await engine.run_agent_node(name)
        except StepFailed as failure:
            return {"agent": name, "status": "FAILED", "kind": failure.kind, "node": failure.node,
                    "message": failure.message}
        return {"agent": name, "status": "OK", "output": output.model_dump(mode="json")}

    return FunctionNode(func=run_agent, name=node_name(name))


def stage_inputs(names: list[str], node_input: Any) -> dict[str, Any]:
    """The agent outputs a stage node receives: the JoinNode's dict, or one agent's output."""
    if len(names) == 1:
        return {names[0]: node_input}
    received = node_input if isinstance(node_input, dict) else {}
    return {name: received.get(node_name(name)) for name in names}


def _stage_node(engine: Engine, stage: str, names: list[str]) -> FunctionNode:
    async def apply_stage(node_input: Any = None) -> dict:
        engine.apply_stage(stage, names, stage_inputs(names, node_input))
        return {"stage": stage, "agents": names}

    return FunctionNode(func=apply_stage, name=f"stage_{stage}")


def build_team_workflow(engine: Engine, planned: set[str] | list[str]) -> Workflow:
    """The ADK graph for the planned agents (fan-out, join, stage node per stage)."""
    chain: list[Any] = [START]
    for stage, names in planned_stages(planned):
        agents = tuple(_agent_node(engine, name) for name in names)
        if len(agents) == 1:
            chain.append(agents[0])
        else:
            chain += [agents, JoinNode(name=f"join_{stage}")]
        chain.append(_stage_node(engine, stage, names))
    return Workflow(
        name="weather_risk_agent_team",
        description="Fan-out/fan-in of the routed specialist agents; code decides order and gates.",
        edges=[tuple(chain)],
    )


def graph_outline(planned: set[str] | list[str]) -> list[str]:
    """A readable outline of the graph (audit entry and documentation)."""
    parts = ["START"]
    for stage, names in planned_stages(planned):
        nodes = [f"agent_{name}" for name in names]
        parts.append(nodes[0] if len(nodes) == 1 else "(" + " ‖ ".join(nodes) + f") → join_{stage}")
        parts.append(f"stage_{stage}")
    return parts


async def run_team_workflow(engine: Engine, planned: set[str] | list[str]) -> None:
    """Run the graph to its end. Errors of a node (e.g. ``WorkflowStop``) are re-raised."""
    workflow = build_team_workflow(engine, planned)
    runner = InMemoryRunner(node=workflow, app_name=APP_NAME)
    try:
        session = await runner.session_service.create_session(app_name=APP_NAME, user_id="workflow")
        message = types.Content(role="user", parts=[types.Part(
            text=json.dumps({"workflow_id": engine.state.workflow_id}))])
        async for _ in runner.run_async(user_id="workflow", session_id=session.id, new_message=message):
            pass  # agent outputs travel as event outputs; stage nodes store them in the state
    finally:
        await runner.close()
