"""ADK evaluation of the weather sub-agent swiss_weather_agent (google.adk.evaluation.AgentEvaluator).

Eval cases: tests/fixtures/weather_agent_eval/weather_agent.evalset.json (EvalSet schema,
editable without Python). The agent is evaluated directly, not through the summarizer: there
its argument is free text (swiss_weather_agent(request=...)), here the MCP call
get_current_swiss_weather and its `place` argument can be compared exactly.

Two metrics per case:

- tool_trajectory_avg_score (IN_ORDER): the expected tool calls happen in this order, with
  their arguments; extra calls are allowed.
- rubric_based_final_response_quality_v1: an LLM judge checks the answer against the case's
  rubrics plus one rubric for all cases (answer in German). The weather data is live, so there
  is no fixed reference answer.

test_weather_evalset_matches_mcp_tools runs offline on every pytest run: the eval set parses
and names only tools and parameters of the weather MCP server. test_weather_agent_adk_eval makes
REAL LLM CALLS (costs) and calls the weather API: skipped unless RUN_SUMMARYZER_EVAL=1. Needs the
usual Vertex AI settings in .env (ADC); the judge uses DEFAULT_LLM_MODEL (same region).

  $env:RUN_SUMMARYZER_EVAL="1"; .venv\\Scripts\\python.exe -m pytest tests/test_weather_agent_eval.py -v --no-cov
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

EVALSET_FILE = Path(__file__).parent / "fixtures" / "weather_agent_eval" / "weather_agent.evalset.json"

live = pytest.mark.skipif(os.getenv("RUN_SUMMARYZER_EVAL") != "1",
                          reason="real LLM calls: set RUN_SUMMARYZER_EVAL=1 to run")


def load_eval_set():
    from google.adk.evaluation.eval_set import EvalSet

    return EvalSet.model_validate_json(EVALSET_FILE.read_text(encoding="utf-8"))


def eval_config():
    from google.adk.evaluation.eval_config import EvalConfig
    from google.adk.evaluation.eval_metrics import (
        JudgeModelOptions,
        RubricsBasedCriterion,
        ToolTrajectoryCriterion,
    )
    from google.adk.evaluation.eval_rubrics import Rubric, RubricContent

    from app import config

    return EvalConfig(criteria={
        "tool_trajectory_avg_score": ToolTrajectoryCriterion(
            threshold=1.0, match_type=ToolTrajectoryCriterion.MatchType.IN_ORDER
        ),
        "rubric_based_final_response_quality_v1": RubricsBasedCriterion(
            # Fraction of rubrics met; with 3 or more rubrics per case one may fail.
            threshold=0.6,
            judge_model_options=JudgeModelOptions(
                judge_model=config.DEFAULT_LLM_MODEL, num_samples=3
            ),
            rubrics=[Rubric(
                rubric_id="answers_in_german",
                rubric_content=RubricContent(
                    text_property="The response is written in German, the language of the request."
                ),
            )],
        ),
    })


def test_weather_evalset_matches_mcp_tools():
    """Expected weather calls name a tool of the MCP server and only its parameters."""
    from app.weather_mcp import server

    tools = {tool.name: tool for tool in asyncio.run(server.mcp.list_tools())}
    eval_set = load_eval_set()
    eval_config()  # the config validates as well

    ids = [case.eval_id for case in eval_set.eval_cases]
    assert len(ids) == len(set(ids)) >= 2
    for case in eval_set.eval_cases:
        assert case.rubrics, f"{case.eval_id}: no rubrics"
        for invocation in case.conversation:
            for call in invocation.intermediate_data.tool_uses:
                assert call.name in tools, f"{case.eval_id}: unknown tool {call.name}"
                parameters = tools[call.name].inputSchema["properties"]
                assert set(call.args) <= set(parameters), f"{case.eval_id}: {call.args}"


@live
def test_weather_agent_adk_eval():
    from google.adk.evaluation.agent_evaluator import AgentEvaluator

    from app.agent_repo.summaryzer_agent.agent import weather_agent

    # Raises an AssertionError that lists every failed case and metric.
    asyncio.run(AgentEvaluator.evaluate_eval_set(
        agent_module=weather_agent,
        eval_set=load_eval_set(),
        eval_config=eval_config(),
        num_runs=1,
        print_detailed_results=True,
    ))
