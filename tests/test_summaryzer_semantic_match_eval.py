"""ADK evaluation: the summarizer's answers match reference summaries in meaning.

Eval cases: tests/fixtures/summaryzer_eval/summaryzer_semantic_match.evalset.json (its own set;
edit it without affecting test_summaryzer_rouge_match_eval.py). Every case has a reference
answer (final_response).

Metric final_response_match_v2: an LLM judge decides whether the answer says the same as the
reference, in whatever words. Score = share of judge samples that rate it a match. Unlike
ROUGE it also fails an answer with similar words but wrong facts (e.g. wrong numbers).

test_semantic_evalset_has_references runs offline on every pytest run.
test_summaryzer_semantic_match makes REAL LLM CALLS (costs): skipped unless
RUN_SUMMARYZER_EVAL=1. Per case 1–4 agent calls plus 3 judge samples. Needs the usual Vertex AI
settings in .env (ADC); the judge uses DEFAULT_LLM_MODEL (same region).

  $env:RUN_SUMMARYZER_EVAL="1"; .venv\\Scripts\\python.exe -m pytest tests/test_summaryzer_semantic_match_eval.py -v --no-cov
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

EVALSET_FILE = Path(__file__).parent / "fixtures" / "summaryzer_eval" / "summaryzer_semantic_match.evalset.json"

live = pytest.mark.skipif(os.getenv("RUN_SUMMARYZER_EVAL") != "1",
                          reason="real LLM calls: set RUN_SUMMARYZER_EVAL=1 to run")

# Share of judge samples that rate the answer a match. First live run (2026-12-11): 1.0 per case.
SEMANTIC_THRESHOLD = 0.8


def load_eval_set():
    from google.adk.evaluation.eval_set import EvalSet

    return EvalSet.model_validate_json(EVALSET_FILE.read_text(encoding="utf-8"))


def eval_config():
    from google.adk.evaluation.eval_config import EvalConfig
    from google.adk.evaluation.eval_metrics import JudgeModelOptions, LlmAsAJudgeCriterion

    from app import config

    return EvalConfig(criteria={
        "final_response_match_v2": LlmAsAJudgeCriterion(
            threshold=SEMANTIC_THRESHOLD,
            judge_model_options=JudgeModelOptions(
                judge_model=config.DEFAULT_LLM_MODEL, num_samples=3
            ),
        ),
    })


def test_semantic_evalset_has_references():
    eval_set = load_eval_set()
    eval_config()  # the config validates as well

    ids = [case.eval_id for case in eval_set.eval_cases]
    assert len(ids) == len(set(ids)) >= 3
    for case in eval_set.eval_cases:
        for invocation in case.conversation:
            reference = invocation.final_response
            assert reference and reference.parts[0].text.strip(), f"{case.eval_id}: no reference"


@live
def test_summaryzer_semantic_match():
    from google.adk.evaluation.agent_evaluator import AgentEvaluator

    from app.agent_repo.summaryzer_agent import summaryzer_agent

    # Raises an AssertionError that lists every failed case.
    asyncio.run(AgentEvaluator.evaluate_eval_set(
        agent_module=summaryzer_agent,
        eval_set=load_eval_set(),
        eval_config=eval_config(),
        num_runs=1,
        print_detailed_results=True,
    ))
