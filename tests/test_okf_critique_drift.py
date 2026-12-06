"""Drift guard (option A): the criteria of the knowledge base and of the critique agent agree.

The critique agent is built from external_agents/critique_agent/ only, so it cannot read
knowledge/. Its criteria and score rules are duplicated in its prompt; this test fails when
one side changes without the other. Files are read as text: the critique agent is a separate
deployable and is not imported here.
"""

import re
from pathlib import Path

from app.agent_repo.summary_review_agent.critique import CriteriaScores
from okf import load_index

ROOT = Path(__file__).resolve().parents[1]
CRITIQUE_DIR = ROOT / "external_agents" / "critique_agent"


def knowledge_criteria() -> set[str]:
    index = load_index(ROOT / "knowledge")
    return {c.id.removeprefix("criteria/") for c in index.concepts.values() if c.type == "Criterion"}


def critique_prompt() -> str:
    return (CRITIQUE_DIR / "prompt.py").read_text(encoding="utf-8")


def test_same_four_criteria_everywhere():
    in_prompt = set(re.findall(r"^- (\w+): ", critique_prompt().split("Score each criterion", 1)[1].split("overall_score", 1)[0], re.MULTILINE))
    schema = (CRITIQUE_DIR / "schema.py").read_text(encoding="utf-8").split("class CriteriaScores", 1)[1].split("\nclass ", 1)[0]
    in_schema = set(re.findall(r"^\s+(\w+): int = Field", schema, re.MULTILINE))

    expected = {"faithfulness", "coverage", "conciseness", "clarity"}
    assert knowledge_criteria() == expected
    assert in_prompt == expected
    assert in_schema == expected
    assert set(CriteriaScores.model_fields) == expected  # our side of the A2A contract


def test_score_rules_in_the_knowledge_base_match_the_critique_prompt():
    prompt = critique_prompt()
    cap = re.search(r"one clear hallucination: at most (\d+)", prompt).group(1)
    margin = re.search(r"faithfulness \+ (\d+)", prompt).group(1)
    overall, faithfulness = re.search(r"overall_score >= (\d+) AND faithfulness >= (\d+)", prompt).groups()

    text = (ROOT / "knowledge" / "criteria" / "faithfulness.md").read_text(encoding="utf-8")
    assert f"höchstens {cap}**" in text
    assert f"höchstens Faithfulness + {margin}" in text
    assert f"mindestens {overall} und Faithfulness mindestens {faithfulness}" in text
    index = (ROOT / "knowledge" / "criteria" / "index.md").read_text(encoding="utf-8")
    assert f"Gesamtnote ≥ {overall} und Faithfulness ≥ {faithfulness}" in index
