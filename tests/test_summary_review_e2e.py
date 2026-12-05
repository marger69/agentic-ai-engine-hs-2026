"""End-to-end: chat → Summarizer (Gemini/Vertex AI) → real critique agent (A2A) → chat answer.

REAL LLM CALLS (costs): skipped unless RUN_CRITIQUE_E2E=1. Per test 2–6 LLM calls
(1–3 summaries, 1–3 evaluations). Needs in .env: CRITIQUE_AGENT_URL, CRITIQUE_API_KEY and the
usual Vertex AI settings (ADC). Run against Docker or Hugging Face by changing CRITIQUE_AGENT_URL:

  $env:RUN_CRITIQUE_E2E="1"; .venv\\Scripts\\python.exe -m pytest tests/test_summary_review_e2e.py -v --no-cov
"""

from __future__ import annotations

import base64
import os

import pytest

pytestmark = pytest.mark.skipif(os.getenv("RUN_CRITIQUE_E2E") != "1",
                                reason="real LLM calls: set RUN_CRITIQUE_E2E=1 to run")

ORIGINAL = (
    "Am Montag fielen in Bern innerhalb von sechs Stunden 40 mm Regen. Die Aare stieg um 30 cm, "
    "blieb aber unter der Hochwasser-Warnstufe. Die Stadt sperrte vorsorglich zwei Uferwege. "
    "Für Dienstag erwartet MeteoSchweiz trockenes Wetter."
)


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    from app.api.fastapi_app import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


def ask(client, message: str, files: list[dict] | None = None) -> str:
    with client.websocket_connect("/api/v1/ws/chat") as ws:
        ws.receive_json()
        ws.send_json({"action": "select_agent", "agent_id": "summary_review_agent"})
        assert ws.receive_json()["type"] == "agent_ready"
        ws.send_json({"action": "message", "message": message, "files": files or [], "ui_language": "de"})
        answers = []
        while (reply := ws.receive_json())["type"] != "done":
            assert reply["type"] != "error", reply
            answers.append(reply["content"])
    assert len(answers) == 1
    return answers[0]


def check(answer: str) -> None:
    summary, _, evaluation = answer.partition("\n---\n")
    assert summary.strip(), answer
    assert "nicht evaluiert" not in evaluation, f"critique agent not reachable: {evaluation}"
    assert "/10**" in evaluation and ("akzeptiert" in evaluation or "beste von" in evaluation), evaluation
    print("\n" + answer)


def test_text(client):
    check(ask(client, ORIGINAL))


def test_file_upload(client):
    upload = {"name": "unwetter-bern.md", "mime": "text/markdown",
              "data": base64.b64encode(ORIGINAL.encode("utf-8")).decode()}
    check(ask(client, "Fasse den Bericht in zwei Sätzen zusammen.", [upload]))
