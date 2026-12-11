"""Offline checks for the ``adk web`` entry points in adk_web/ (Lecture 6, slide 194).

``adk web adk_web`` must find the Summarizer as an app and show its eval set in the Eval tab.
These tests use the same ADK classes the dev server uses (``AgentLoader``,
``LocalEvalSetsManager``); no model call, no server.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENTS_DIR = ROOT / "adk_web"
APP_NAME = "summaryzer_agent"
EVAL_SET_ID = "summaryzer_agent_core"
FIXTURE = ROOT / "tests" / "fixtures" / "summaryzer_eval" / "summaryzer.evalset.json"


def test_adk_web_loads_the_summarizer(monkeypatch):
    monkeypatch.setenv("GOOGLE_GENAI_USE_ENTERPRISE", "FALSE")
    monkeypatch.setenv("SESSION_BACKEND", "IN_MEMORY")
    from google.adk.cli.utils.agent_loader import AgentLoader

    from app.agent_repo.summaryzer_agent import summaryzer_agent

    loader = AgentLoader(str(AGENTS_DIR))
    assert APP_NAME in loader.list_agents()
    assert loader.load_agent(APP_NAME) is summaryzer_agent


def test_adk_web_lists_the_eval_set():
    from google.adk.evaluation.local_eval_sets_manager import LocalEvalSetsManager

    manager = LocalEvalSetsManager(agents_dir=str(AGENTS_DIR))
    assert manager.list_eval_sets(APP_NAME) == [EVAL_SET_ID]
    eval_set = manager.get_eval_set(APP_NAME, EVAL_SET_ID)
    assert eval_set is not None and len(eval_set.eval_cases) >= 5


def test_adk_web_eval_set_matches_test_fixture():
    """The Web UI copy and the pytest fixture must stay the same eval set."""
    web_copy = AGENTS_DIR / APP_NAME / f"{EVAL_SET_ID}.evalset.json"
    assert json.loads(web_copy.read_text(encoding="utf-8")) == json.loads(FIXTURE.read_text(encoding="utf-8"))
