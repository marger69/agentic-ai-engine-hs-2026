"""ADK evaluation: word overlap (ROUGE-1) between the summarizer's answers and reference summaries.

Eval cases: tests/fixtures/summaryzer_eval/summaryzer_rouge_match.evalset.json (its own set;
edit it without affecting test_summaryzer_semantic_match_eval.py). Every case has a reference
answer (final_response).

Metric response_match_score: ROUGE-1 F1, the word overlap between answer and reference (0–1).
Strict for summaries: a good paraphrase often scores only 0.3–0.5, and the default tokenizer
splits words at umlauts. A trend measure, not a hard quality criterion; it does not notice
wrong facts in similar words (that is what the semantic test is for).

test_rouge_evalset_has_references runs offline on every pytest run.
test_summaryzer_rouge_match makes REAL LLM CALLS (costs): skipped unless RUN_SUMMARYZER_EVAL=1.
Per case 1–4 agent calls; ROUGE itself needs no LLM. Needs the usual Vertex AI settings in .env.

  $env:RUN_SUMMARYZER_EVAL="1"; .venv\\Scripts\\python.exe -m pytest tests/test_summaryzer_rouge_match_eval.py -v --no-cov
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

EVALSET_FILE = Path(__file__).parent / "fixtures" / "summaryzer_eval" / "summaryzer_rouge_match.evalset.json"

live = pytest.mark.skipif(os.getenv("RUN_SUMMARYZER_EVAL") != "1",
                          reason="real LLM calls: set RUN_SUMMARYZER_EVAL=1 to run")

# ROUGE-1 F1. Live run 2026-12-11: 0.53–0.70 for free summaries, 1.0 for the extractive case;
# 0.4 leaves room for rewording.
ROUGE_THRESHOLD = 0.4


def load_eval_set():
    from google.adk.evaluation.eval_set import EvalSet

    return EvalSet.model_validate_json(EVALSET_FILE.read_text(encoding="utf-8"))


def eval_config():
    from google.adk.evaluation.eval_config import EvalConfig

    return EvalConfig(criteria={"response_match_score": ROUGE_THRESHOLD})


def test_rouge_evalset_has_references():
    eval_set = load_eval_set()
    eval_config()  # the config validates as well

    ids = [case.eval_id for case in eval_set.eval_cases]
    assert len(ids) == len(set(ids)) >= 3
    for case in eval_set.eval_cases:
        for invocation in case.conversation:
            reference = invocation.final_response
            assert reference and reference.parts[0].text.strip(), f"{case.eval_id}: no reference"


@live
def test_summaryzer_rouge_match():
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
