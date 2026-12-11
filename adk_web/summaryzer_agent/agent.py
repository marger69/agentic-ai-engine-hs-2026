"""Entry point of the Summarizer for ``adk web`` (Lecture 6, "Perform evaluation", slide 194).

``adk web adk_web`` lists every folder in ``adk_web/`` as an app and loads ``root_agent`` from
its ``agent.py``. This module only re-exports the real agent from ``app/agent_repo``; the agent
itself is not duplicated.

The eval set next to this file (``summaryzer_agent_core.evalset.json``) is what the Web UI shows
in its *Eval* tab. It is a copy of ``tests/fixtures/summaryzer_eval/summaryzer.evalset.json``;
``tests/test_adk_web_agents.py`` fails if the two differ.
"""

import sys
from pathlib import Path

# adk web puts adk_web/ on sys.path, not the repository root that holds the ``app`` package.
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.agent_repo.summaryzer_agent import summaryzer_agent as root_agent  # noqa: E402

__all__ = ["root_agent"]
