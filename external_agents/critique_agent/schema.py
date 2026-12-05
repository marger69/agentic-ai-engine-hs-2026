"""Output contract of the critique agent and the code-side verdict rule."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ACCEPT_MIN_OVERALL = 7
ACCEPT_MIN_FAITHFULNESS = 8


class CriteriaScores(BaseModel):
    """Scores from 1 (very poor) to 10 (excellent) per criterion."""

    faithfulness: int = Field(ge=1, le=10, description="Only facts supported by the original; no hallucinations.")
    coverage: int = Field(ge=1, le=10, description="The key statements of the original are covered.")
    conciseness: int = Field(ge=1, le=10, description="Short, no repetition, no filler.")
    clarity: int = Field(ge=1, le=10, description="Clear language and structure.")


class SummaryEvaluation(BaseModel):
    """Result of one evaluation (LLM-as-a-Judge)."""

    overall_score: int = Field(ge=1, le=10, description="Overall quality from 1 to 10.")
    criteria: CriteriaScores
    issues: list[str] = Field(description="Concrete problems found in the summary.")
    suggestions: list[str] = Field(description="Concrete, actionable improvements for the next version.")
    verdict: Literal["accept", "revise"]


def expected_verdict(overall_score: int, faithfulness: int) -> Literal["accept", "revise"]:
    """accept only if overall_score >= 7 and faithfulness >= 8, otherwise revise."""
    if overall_score >= ACCEPT_MIN_OVERALL and faithfulness >= ACCEPT_MIN_FAITHFULNESS:
        return "accept"
    return "revise"


def enforce_verdict_rule(evaluation: SummaryEvaluation) -> SummaryEvaluation:
    """Return the evaluation with the verdict the rule requires (code decides, not the model)."""
    verdict = expected_verdict(evaluation.overall_score, evaluation.criteria.faithfulness)
    if verdict == evaluation.verdict:
        return evaluation
    return evaluation.model_copy(update={"verdict": verdict})


def incomplete_input_evaluation(missing: list[str]) -> SummaryEvaluation:
    """Deterministic result when the request lacks the original or the summary (no LLM call)."""
    return SummaryEvaluation(
        overall_score=1,
        criteria=CriteriaScores(faithfulness=1, coverage=1, conciseness=1, clarity=1),
        issues=[f"Input incomplete: missing {', '.join(missing)}. Nothing was evaluated."],
        suggestions=["Send the original inside <ORIGINAL>...</ORIGINAL> and the summary inside <SUMMARY>...</SUMMARY>."],
        verdict="revise",
    )
