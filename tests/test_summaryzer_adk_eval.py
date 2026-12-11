"""ADK evaluation of the summarizer agent (google.adk.evaluation.AgentEvaluator).

Eval cases: tests/fixtures/summaryzer_eval/summaryzer.evalset.json (EvalSet schema, editable
without Python). The weather sub-agent has its own eval: tests/test_weather_agent_eval.py.

Two metrics per case:

- tool_trajectory_avg_score (IN_ORDER): the expected tool calls happen in this order, with
  their arguments; extra calls (e.g. okf_search) are allowed.
- rubric_based_final_response_quality_v1: an LLM judge checks the answer against the case's
  rubrics plus one rubric for all cases (answer in German).

test_evalset_matches_agent runs offline on every pytest run: the eval set parses and names
only tools the agent has. test_summaryzer_adk_eval makes REAL LLM CALLS (costs): skipped unless
RUN_SUMMARYZER_EVAL=1. Per case 1–4 agent calls plus 3 judge samples, 5 cases. Needs the usual
Vertex AI settings in .env (ADC); the judge uses DEFAULT_LLM_MODEL, so it runs in the same region.

  $env:RUN_SUMMARYZER_EVAL="1"; .venv\\Scripts\\python.exe -m pytest tests/test_summaryzer_adk_eval.py -v --no-cov
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

EVALSET_FILE = Path(__file__).parent / "fixtures" / "summaryzer_eval" / "summaryzer.evalset.json"

live = pytest.mark.skipif(os.getenv("RUN_SUMMARYZER_EVAL") != "1",
                          reason="real LLM calls: set RUN_SUMMARYZER_EVAL=1 to run")


def load_eval_set(path: Path = EVALSET_FILE):
    from google.adk.evaluation.eval_set import EvalSet

    return EvalSet.model_validate_json(path.read_text(encoding="utf-8"))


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
            # Fraction of rubrics met; with 3 rubrics per case one may fail.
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


def tool_names(agent) -> set[str]:
    return {getattr(tool, "name", None) or getattr(tool, "__name__", "") for tool in agent.tools}


def test_evalset_matches_agent(monkeypatch):
    monkeypatch.setenv("GOOGLE_GENAI_USE_ENTERPRISE", "FALSE")
    monkeypatch.setenv("SESSION_BACKEND", "IN_MEMORY")
    from app.agent_repo.summaryzer_agent import summaryzer_agent

    eval_set = load_eval_set()
    eval_config()  # the config validates as well

    ids = [case.eval_id for case in eval_set.eval_cases]
    assert len(ids) == len(set(ids)) >= 5
    available = tool_names(summaryzer_agent)
    for case in eval_set.eval_cases:
        assert case.rubrics, f"{case.eval_id}: no rubrics"
        for invocation in case.conversation:
            for call in invocation.intermediate_data.tool_uses:
                assert call.name in available, f"{case.eval_id}: unknown tool {call.name}"


@live
def test_summaryzer_adk_eval():
    from google.adk.evaluation.agent_evaluator import AgentEvaluator

    from app.agent_repo.summaryzer_agent import summaryzer_agent

    # Raises an AssertionError that lists every failed case and metric.
    asyncio.run(AgentEvaluator.evaluate_eval_set(
        agent_module=summaryzer_agent,
        eval_set=load_eval_set(),
        eval_config=eval_config(),
        num_runs=1,
        print_detailed_results=True,
    ))
