"""Summarizer + critique agent (A2A) workflow – offline: fake LLMs, no network, no GCP costs.

Workflow tests talk real A2A (JSON-RPC) to a critique server built with ``to_a2a`` that runs in
the test process (httpx ASGITransport) and requires the X-API-Key header. The chat test drives
the WebSocket endpoint with a file upload against a minimal A2A stand-in (httpx MockTransport).
"""

from __future__ import annotations

import asyncio
import base64
import json
from typing import Any, AsyncGenerator

import httpx
import pytest
from google.adk.agents import LlmAgent
from google.adk.apps.app import App
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
from structlog.testing import capture_logs

from app.agent_repo.summary_review_agent import workflow as review
from app.agent_repo.summary_review_agent.critique import critique_http_client, critique_request_text

CRITIQUE_URL = "http://127.0.0.1:7860"
API_KEY = "test-key-not-a-secret"
GERMAN_HINT = "[Antwortsprache: Bitte antworte auf Deutsch.]"


class FakeLlm(BaseLlm):
    """Answers from a list (the last one repeats) and records the requests."""

    model: str = "fake"
    answers: list[str] = []
    requests: list[LlmRequest] = []

    async def generate_content_async(self, llm_request: LlmRequest, stream: bool = False) -> AsyncGenerator[LlmResponse, None]:
        self.requests.append(llm_request)
        answer = self.answers[min(len(self.requests), len(self.answers)) - 1]
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=answer)]))

    def texts(self, index: int) -> str:
        return "\n".join(part.text or "" for content in self.requests[index].contents for part in content.parts or [])


def evaluation(overall: int, faithfulness: int, verdict: str, suggestion: str = "Add the 30 cm.") -> str:
    return json.dumps({
        "overall_score": overall,
        "criteria": {"faithfulness": faithfulness, "coverage": 7, "conciseness": 8, "clarity": 8},
        "issues": [f"issue at {overall}"], "suggestions": [suggestion], "verdict": verdict,
    })


class RequireApiKey:
    """Like the critique agent's middleware: public card, everything else needs the key."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] == "http" and not scope["path"].startswith("/.well-known/"):
            if dict(scope["headers"]).get(b"x-api-key") != API_KEY.encode():
                from starlette.responses import JSONResponse

                await JSONResponse({"error": "invalid key"}, status_code=401)(scope, receive, send)
                return
        await self.app(scope, receive, send)


async def run_review(text: str, summaries: list[str], critiques: list[str], *, files: list[tuple[str, str]] = (),
                     api_key: str = API_KEY, reachable: bool = True, summarizer: BaseLlm | None = None) -> dict:
    """Run the workflow once against an in-process A2A critique server; returns everything to check.

    summarizer: a custom fake model (e.g. one that calls tools); default answers from summaries.
    """
    from google.adk.a2a.utils.agent_to_a2a import to_a2a

    summarizer = summarizer or FakeLlm(answers=summaries, requests=[])
    critic = FakeLlm(answers=critiques, requests=[])
    server = to_a2a(LlmAgent(name="critique_agent", model=critic, instruction="Judge."), host="127.0.0.1", port=7860)
    transport = httpx.ASGITransport(app=RequireApiKey(server)) if reachable else None
    url = CRITIQUE_URL if reachable else "http://127.0.0.1:9"  # port 9: connection refused
    async with server.router.lifespan_context(server), critique_http_client(api_key, 5, transport) as http:
        workflow = review.build_review_workflow(summarizer_model=summarizer, critique_url=url, http_client=http)
        runner = Runner(app=App(name="review_test", root_agent=workflow),
                        session_service=InMemorySessionService())
        session = await runner.session_service.create_session(app_name="review_test", user_id="u")
        parts = [types.Part(text=f"[File: {name}]\n{content}") for name, content in files] + [types.Part(text=text)]
        events = [event async for event in runner.run_async(
            user_id="u", session_id=session.id, new_message=types.Content(role="user", parts=parts))]
        state = (await runner.session_service.get_session(app_name="review_test", user_id="u", session_id=session.id)).state
    final = [e for e in events if e.author == review.WORKFLOW_NAME and e.content and e.content.parts]
    return {"summarizer": summarizer, "critic": critic, "events": events, "state": state,
            "answer": final[-1].content.parts[0].text if final else ""}


ORIGINAL = "On Monday 40 mm of rain fell in Bern. The Aare rose by 30 cm but stayed below the warning level."


def test_accept_in_round_one_ends_the_loop():
    result = asyncio.run(run_review(f"{ORIGINAL}\n\n{GERMAN_HINT}", ["Starker Regen in Bern."], [evaluation(8, 9, "accept")]))
    state = result["state"]

    assert len(result["summarizer"].requests) == 1 and len(result["critic"].requests) == 1
    assert state["review_status"] == "accepted" and state["review_round"] == 1
    assert state["review_best"]["summary"] == "Starker Regen in Bern." and state["review_best"]["round"] == 1
    assert state["review_evaluations"][0]["overall_score"] == 8
    assert state["review_original"] == ORIGINAL and state["review_language"] == "de"
    answer = result["answer"]
    assert answer.startswith("Starker Regen in Bern.")
    assert "**8/10** · ✅ akzeptiert · Version 1 von 1" in answer
    assert "Treue 9 · Abdeckung 7 · Prägnanz 8 · Klarheit 8" in answer


def test_critique_gets_exactly_original_and_summary_with_api_key():
    result = asyncio.run(run_review(ORIGINAL, ["Rain in Bern."], [evaluation(8, 9, "accept")]))
    received = result["critic"].texts(0)

    assert received == critique_request_text(ORIGINAL, "Rain in Bern.")  # one message, no chat history
    assert len(result["critic"].requests[0].contents) == 1


def test_summarizer_sees_only_the_round_request_and_only_knowledge_tools():
    result = asyncio.run(run_review(f"{ORIGINAL}\n\n{GERMAN_HINT}", ["S1"], [evaluation(8, 9, "accept")]))
    request = result["summarizer"].requests[0]

    assert len(request.contents) == 1  # include_contents="none": no chat history
    assert "<ORIGINAL>\n" + ORIGINAL in result["summarizer"].texts(0)
    assert "Write the summary in German." in result["summarizer"].texts(0)
    assert GERMAN_HINT not in result["summarizer"].texts(0)
    # Lecture 4 (OKF): only the two look-up tools of the team knowledge base.
    assert [f.name for tool in request.config.tools for f in tool.function_declarations] == ["okf_search", "okf_read"]


def test_revise_loop_feeds_suggestions_back_and_the_best_version_wins():
    critiques = [evaluation(5, 6, "revise", "Mention the 30 cm."), evaluation(8, 7, "revise", "Say: below warning level."),
                 evaluation(6, 7, "revise", "Shorter.")]
    result = asyncio.run(run_review(ORIGINAL, ["V1", "V2", "V3"], critiques))
    state, summarizer = result["state"], result["summarizer"]

    assert len(summarizer.requests) == 3 and len(result["critic"].requests) == 3  # 1 + MAX_REVISIONS rounds
    second = summarizer.texts(1)
    assert "Mention the 30 cm." in second and "<PREVIOUS_SUMMARY>\nV1\n" in second and "scored it 5/10" in second
    assert "Say: below warning level." in summarizer.texts(2) and "<PREVIOUS_SUMMARY>\nV2\n" in summarizer.texts(2)
    assert state["review_status"] == "max_revisions" and state["review_round"] == 3
    assert state["review_best"]["round"] == 2 and state["review_best"]["summary"] == "V2"
    assert [e["overall_score"] for e in state["review_evaluations"]] == [5, 8, 6]
    answer = result["answer"]
    assert answer.startswith("V2") and "**8/10**" in answer and "beste von 3 Versionen" in answer
    assert "Verlauf: 5/10 → 8/10 → 6/10" in answer


def test_accept_after_one_revision():
    result = asyncio.run(run_review(ORIGINAL, ["V1", "V2"], [evaluation(5, 6, "revise"), evaluation(9, 9, "accept")]))

    assert len(result["summarizer"].requests) == 2
    assert result["state"]["review_status"] == "accepted" and result["state"]["review_best"]["summary"] == "V2"
    assert result["answer"].startswith("V2") and "Version 2 von 2" in result["answer"]


def test_uploaded_file_is_the_original_and_typed_text_the_instructions():
    result = asyncio.run(run_review("Bitte in einem Satz.", ["S"], [evaluation(8, 9, "accept")],
                                    files=[("bericht.md", ORIGINAL)]))

    assert result["state"]["review_original"] == ORIGINAL
    assert result["state"]["review_instructions"] == "Bitte in einem Satz."
    assert result["critic"].texts(0) == critique_request_text(ORIGINAL, "S")
    assert "User instructions" in result["summarizer"].texts(0)


def test_unreachable_critique_shows_not_evaluated_and_logs_the_error():
    with capture_logs() as logs:
        result = asyncio.run(run_review(ORIGINAL, ["V1", "V2"], [evaluation(8, 9, "accept")], reachable=False))

    assert len(result["summarizer"].requests) == 1  # no revision without an evaluation
    assert result["state"]["review_status"] == "not_evaluated"
    assert result["answer"].startswith("V1") and "nicht evaluiert" in result["answer"]
    warning = [entry for entry in logs if entry["event"].startswith("Critique agent unavailable")]
    assert warning and warning[0]["log_level"] == "warning" and warning[0]["error"]
    assert ORIGINAL not in json.dumps(logs, default=str)  # no user content in the log


def test_wrong_api_key_is_not_evaluated():
    result = asyncio.run(run_review(ORIGINAL, ["V1"], [evaluation(8, 9, "accept")], api_key="wrong"))

    assert result["state"]["review_status"] == "not_evaluated" and not result["critic"].requests


def test_invalid_critique_answer_is_not_evaluated():
    result = asyncio.run(run_review(ORIGINAL, ["V1"], ["no json"]))

    assert result["state"]["review_status"] == "not_evaluated" and "nicht evaluiert" in result["answer"]


def test_failure_after_an_evaluated_round_keeps_the_best_evaluated_version():
    state = {}

    class Ctx:
        def __init__(self) -> None:
            self.state = state
            self.session = type("S", (), {"events": []})()

    ctx = Ctx()
    review.prepare(ctx, types.Content(role="user", parts=[types.Part(text=ORIGINAL)]))
    review.record(ctx, "V1")
    assert review.judge(ctx, evaluation(5, 6, "revise")).actions.route == "revise"
    review.record(ctx, "V2")
    assert review.judge(ctx, None).actions.route == "done"
    assert state["review_status"] == "not_evaluated" and state["review_best"]["summary"] == "V1"
    answer = review.render_answer(state["review_best"], state["review_evaluations"], state["review_status"], "en")
    assert answer.startswith("V1") and "further revision not evaluated" in answer


def test_graph_routes_and_limits():
    workflow = review.build_review_workflow(summarizer_model=FakeLlm(answers=["x"], requests=[]))
    routes = {(e.from_node.name, e.to_node.name): e.route for e in workflow.graph.edges}

    assert routes[("judge", "review_summarizer")] == "revise"
    assert routes[("judge", "finalize")] == "done"
    assert ("critique_agent", "judge") in routes
    assert review.MAX_REVISIONS == 2 and review.MAX_ROUNDS == 3


def test_answer_labels_follow_the_ui_language():
    best = {"round": 1, "summary": "S", "evaluation": {"overall_score": 8, "verdict": "accept",
            "criteria": {"faithfulness": 9, "coverage": 7, "conciseness": 8, "clarity": 8}}}
    for language, word in {"de": "akzeptiert", "en": "accepted", "fr": "acceptée", "ja": "承認"}.items():
        assert word in review.render_answer(best, [best["evaluation"]], "accepted", language)
    assert "nicht evaluiert" in review.render_answer({"summary": "S", "evaluation": None}, [], "not_evaluated", "de")


# ── Chat (WebSocket) end to end ──────────────────────────────────────────


def a2a_stand_in(seen_headers: list[dict]) -> httpx.MockTransport:
    """Minimal A2A server: public Agent Card and message/send returning a completed task."""
    from a2a.types import AgentCapabilities, AgentCard

    card = AgentCard(name="critique_agent", description="test", url=CRITIQUE_URL + "/", version="1",
                     capabilities=AgentCapabilities(streaming=False), default_input_modes=["text/plain"],
                     default_output_modes=["application/json"], skills=[])

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(dict(request.headers))
        if request.url.path.endswith("agent-card.json"):
            return httpx.Response(200, json=card.model_dump(mode="json", by_alias=True, exclude_none=True))
        body = json.loads(request.content)
        task = {"kind": "task", "id": "t1", "contextId": "c1",
                "status": {"state": "completed"},
                "artifacts": [{"artifactId": "a1", "parts": [{"kind": "text", "text": evaluation(9, 9, "accept")}]}]}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": task})

    return httpx.MockTransport(handler)


@pytest.fixture
def client(monkeypatch):
    import google.auth
    from google.auth.credentials import AnonymousCredentials

    monkeypatch.setattr(google.auth, "default", lambda *args, **kwargs: (AnonymousCredentials(), "test-project"))
    monkeypatch.setenv("GOOGLE_GENAI_USE_ENTERPRISE", "FALSE")
    monkeypatch.setenv("SESSION_BACKEND", "IN_MEMORY")
    from app import config

    monkeypatch.setattr(config, "USE_ENTERPRISE", False)
    monkeypatch.setattr(config, "SESSION_BACKEND", "IN_MEMORY")
    from fastapi.testclient import TestClient
    from app.api.fastapi_app import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


def test_chat_upload_shows_only_the_final_answer(client, monkeypatch):
    from app.agent_repo import AGENT_REGISTRY, list_agents

    seen_headers: list[dict] = []
    summarizer = FakeLlm(answers=["Regen in Bern, Aare +30 cm."], requests=[])
    http = critique_http_client(API_KEY, 5, a2a_stand_in(seen_headers))
    workflow = review.build_review_workflow(summarizer_model=summarizer, critique_url=CRITIQUE_URL, http_client=http)
    monkeypatch.setitem(AGENT_REGISTRY["summary_review_agent"], "agent", workflow)

    meta = next(item for item in list_agents() if item["id"] == "summary_review_agent")
    assert meta["accepts_files"] and meta["greeting"]

    upload = {"name": "bericht.md", "mime": "text/markdown", "data": base64.b64encode(ORIGINAL.encode()).decode()}
    with client.websocket_connect("/api/v1/ws/chat") as ws:
        ws.receive_json()
        ws.send_json({"action": "select_agent", "agent_id": "summary_review_agent"})
        assert ws.receive_json()["type"] == "agent_ready"
        ws.send_json({"action": "message", "message": "Kurz bitte.", "files": [upload], "ui_language": "de"})
        messages = []
        while (message := ws.receive_json())["type"] != "done":
            messages.append(message)

    assert len(messages) == 1  # no intermediate summary, no critique JSON in the chat
    assert messages[0]["author"] == "summary_review_agent"
    assert messages[0]["content"].startswith("Regen in Bern, Aare +30 cm.")
    assert "**9/10** · ✅ akzeptiert" in messages[0]["content"]
    assert all(headers.get("x-api-key") == API_KEY for headers in seen_headers[1:])  # RPC call carries the key
    assert "<ORIGINAL>\n" + ORIGINAL in summarizer.texts(0) and "Kurz bitte." in summarizer.texts(0)
