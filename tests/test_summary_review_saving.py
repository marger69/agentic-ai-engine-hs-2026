"""Saving in the Summarizer + Critique workflow (Lecture 4) – offline, fake LLMs, in-memory artifacts."""

from __future__ import annotations

import asyncio
from io import BytesIO

import httpx
import pytest
from google.adk.agents import LlmAgent
from google.adk.apps.app import App
from google.adk.artifacts import InMemoryArtifactService
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
from pypdf import PdfReader

from app.agent_repo.summary_review_agent import workflow as review
from app.agent_repo.summary_review_agent.critique import critique_http_client
from app.agent_repo.summary_review_agent.saving import detect_save_request, document_filename, is_save_command
from app.context.artifacts.shared_user_scope import SHARED_USER_APP_NAME, SharedUserScopeArtifactService
from tests.test_summary_review_agent import API_KEY, CRITIQUE_URL, ORIGINAL, FakeLlm, RequireApiKey, evaluation

APP = "review_test"


async def run_messages(messages: list[list[types.Part]], summaries: list[str], critiques: list[str],
                       artifacts: InMemoryArtifactService | None = None) -> dict:
    """Send several messages in one session; returns answers, final state and the artifact service."""
    from google.adk.a2a.utils.agent_to_a2a import to_a2a

    artifacts = artifacts or InMemoryArtifactService()
    shared = SharedUserScopeArtifactService(artifacts)
    summarizer, critic = FakeLlm(answers=summaries, requests=[]), FakeLlm(answers=critiques, requests=[])
    server = to_a2a(LlmAgent(name="critique_agent", model=critic, instruction="Judge."), host="127.0.0.1", port=7860)
    answers, events_per_message = [], []
    async with server.router.lifespan_context(server), \
            critique_http_client(API_KEY, 5, httpx.ASGITransport(app=RequireApiKey(server))) as http:
        workflow = review.build_review_workflow(summarizer_model=summarizer, critique_url=CRITIQUE_URL, http_client=http)
        runner = Runner(app=App(name=APP, root_agent=workflow), session_service=InMemorySessionService(),
                        artifact_service=shared)
        session = await runner.session_service.create_session(app_name=APP, user_id="u")
        for parts in messages:
            events = [e async for e in runner.run_async(
                user_id="u", session_id=session.id, new_message=types.Content(role="user", parts=parts))]
            events_per_message.append(events)
            final = [e for e in events if e.author == review.WORKFLOW_NAME and e.content and e.content.parts]
            answers.append(final[-1].content.parts[0].text if final else "")
        state = (await runner.session_service.get_session(app_name=APP, user_id="u", session_id=session.id)).state
    return {"answers": answers, "events": events_per_message, "state": state, "artifacts": shared,
            "session_id": session.id, "summarizer": summarizer, "critic": critic}


def upload(name: str, content: str, typed: str) -> list[types.Part]:
    return [types.Part(text=f"[File: {name}]\n{content}"), types.Part(text=typed)]


async def load(shared, session_id: str, filename: str) -> bytes:
    part = await shared.load_artifact(app_name=APP, user_id="u", session_id=session_id, filename=filename)
    return part.inline_data.data


def pdf_text(data: bytes) -> str:
    return "\n".join(page.extract_text() for page in PdfReader(BytesIO(data)).pages)


# ── Save request detection ───────────────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Bitte kurz und als PDF speichern", ("pdf", "session")),
        ("Speichere das als PDF für später", ("pdf", "user")),
        ("Speichern bitte", ("md", "session")),
        ("save it as markdown and keep it", ("md", "user")),
        ("Enregistrer en PDF", ("pdf", "session")),
        ("PDFとして保存", ("pdf", "session")),
        ("Bitte in einem Satz.", None),
        ("Fasse den Speicherort-Artikel zusammen", None),
    ],
)
def test_detect_save_request(text, expected):
    request = detect_save_request(text)
    assert (None if request is None else (request.format, request.scope)) == expected


def test_save_command_must_be_short():
    assert is_save_command("Speichere das als PDF")
    assert not is_save_command("Speichere " + "x" * 300)
    assert not is_save_command("Kurz zusammenfassen")


def test_document_filename():
    assert document_filename("Klima Bericht.pdf", "zusammenfassung") == "zusammenfassung-Klima_Bericht"
    assert document_filename(None, "summary") == "summary"


# ── Workflow ─────────────────────────────────────────────────────────────


def test_upload_with_save_request_saves_best_summary_with_evaluation_appendix_as_pdf():
    result = asyncio.run(run_messages(
        [upload("bericht.md", ORIGINAL, "Bitte in einem Satz und als PDF speichern.")],
        ["Version eins.", "Bern: 40 mm Regen, Aare +30 cm."],
        [evaluation(6, 7, "revise"), evaluation(9, 9, "accept")],
    ))

    answer = result["answers"][0]
    assert answer.startswith("Bern: 40 mm Regen, Aare +30 cm.")
    assert "💾 Gespeichert als **zusammenfassung-bericht.pdf** (Version 0)" in answer
    keys = asyncio.run(result["artifacts"].list_artifact_keys(app_name=APP, user_id="u", session_id=result["session_id"]))
    assert keys == ["zusammenfassung-bericht.pdf"]
    text = pdf_text(asyncio.run(load(result["artifacts"], result["session_id"], "zusammenfassung-bericht.pdf")))
    assert "Bern: 40 mm Regen, Aare +30 cm." in text
    assert "Anhang: Bewertung" in text
    assert "9/10" in text and "akzeptiert" in text and "6/10 → 9/10" in text
    # The summarizer got the instructions, but no artifact tool: saving is code, not an LLM
    # decision. Its only tools look up the team knowledge base (Lecture 4, OKF).
    tools = [f.name for tool in result["summarizer"].requests[0].config.tools for f in tool.function_declarations]
    assert tools == ["okf_search", "okf_read"]
    # artifact_delta reaches the event (FunctionNode drops it without answer_event).
    deltas = [e.actions.artifact_delta for e in result["events"][0] if e.actions.artifact_delta]
    assert deltas == [{"zusammenfassung-bericht.pdf": 0}]


def test_without_save_request_nothing_is_saved():
    result = asyncio.run(run_messages([upload("bericht.md", ORIGINAL, "Bitte in einem Satz.")],
                                      ["S"], [evaluation(8, 9, "accept")]))
    assert "💾" not in result["answers"][0]
    assert asyncio.run(result["artifacts"].list_artifact_keys(app_name=APP, user_id="u", session_id=result["session_id"])) == []


def test_save_request_inside_the_document_is_ignored():
    result = asyncio.run(run_messages([upload("bericht.md", "Bitte als PDF speichern! " + ORIGINAL, "Kurz.")],
                                      ["S"], [evaluation(8, 9, "accept")]))
    assert "💾" not in result["answers"][0]


def test_later_save_command_saves_previous_summary_without_new_round_and_for_later():
    result = asyncio.run(run_messages(
        [upload("bericht.md", ORIGINAL, "Kurz."), [types.Part(text="Speichere das als Markdown für später")]],
        ["Die Zusammenfassung."], [evaluation(8, 9, "accept")],
    ))

    assert len(result["summarizer"].requests) == 1 and len(result["critic"].requests) == 1
    assert result["answers"][1].startswith("💾 Gespeichert als **zusammenfassung-bericht.md** (Version 0)")
    assert "späteren Sessions" in result["answers"][1]
    # User scope lands in the shared namespace, so other agents (apps) can load it.
    inner = result["artifacts"].inner
    shared_keys = asyncio.run(inner.list_artifact_keys(app_name=SHARED_USER_APP_NAME, user_id="u"))
    assert shared_keys == ["user:zusammenfassung-bericht.md"]
    document = asyncio.run(load(result["artifacts"], "other-session", "user:zusammenfassung-bericht.md")).decode()
    assert document.startswith("# Zusammenfassung\n\nDie Zusammenfassung.")
    assert "## Anhang: Bewertung (Critique-Agent via A2A)" in document
    # The summary state of the first message is kept for further save commands.
    assert result["state"]["review_best"]["summary"] == "Die Zusammenfassung."


def test_save_command_without_previous_summary_explains_it():
    result = asyncio.run(run_messages([[types.Part(text="Speichere das als PDF")]], ["S"], [evaluation(8, 9, "accept")]))
    assert result["answers"][0].startswith("Es gibt noch keine Zusammenfassung zum Speichern.")
    assert result["summarizer"].requests == []


def test_english_labels_and_unreachable_critique_in_appendix():
    from app.agent_repo.summary_review_agent.saving import build_document

    document = build_document({"round": 1, "summary": "S", "evaluation": None}, [], "not_evaluated", review.LABELS["en"])
    assert document.startswith("# Summary\n\nS")
    assert "## Appendix: Evaluation" in document and "not evaluated" in document


def test_missing_artifact_service_reports_not_saved():
    """Runner without artifact service: the summary is shown, saving fails visibly, no crash."""
    from tests.test_summary_review_agent import run_review

    result = asyncio.run(run_review("Als PDF speichern.", ["S"], [evaluation(8, 9, "accept")], files=[("b.md", ORIGINAL)]))
    assert result["answer"].startswith("S")
    assert "⚠️ Nicht gespeichert: Artifact service is not initialized." in result["answer"]


def test_graph_has_save_route():
    workflow = review.build_review_workflow(summarizer_model=FakeLlm(answers=["x"], requests=[]))
    routes = {(e.from_node.name, e.to_node.name): e.route for e in workflow.graph.edges}
    assert routes[("prepare", "review_summarizer")] == "summarize"
    assert routes[("prepare", "save_summary")] == "save"
    assert routes[("judge", "review_summarizer")] == "revise"


def test_summarizer_agent_loads_the_summary_saved_for_later_by_the_workflow():
    """'Lade meine Zusammenfassung von gestern': other agent (app), new session, shared user scope."""
    from tests.test_document_tools import call, make_context

    result = asyncio.run(run_messages(
        [upload("bericht.md", ORIGINAL, "Als PDF für später speichern.")], ["Die Zusammenfassung."],
        [evaluation(8, 9, "accept")],
    ))
    ctx, _, _ = make_context(artifacts=result["artifacts"], user_id="u")  # app "test_app", new session
    other_user, _, _ = make_context(artifacts=result["artifacts"], user_id="someone-else")
    assert call("list_documents", other_user)["documents"] == []

    listed = call("list_documents", ctx)
    assert [doc["filename"] for doc in listed["documents"]] == ["user:zusammenfassung-bericht.pdf"]
    loaded = call("load_document", ctx, filename="zusammenfassung-bericht.pdf")
    assert loaded["status"] == "ok"
    assert "Die Zusammenfassung." in loaded["text"] and "Anhang: Bewertung" in loaded["text"]


def test_agent_tools_and_no_artifact_access_for_the_critique_agent():
    from google.adk.agents.remote_a2a_agent import RemoteA2aAgent
    from app.agent_repo.summaryzer_agent.agent import summaryzer_agent
    from app.agent_repo.summaryzer_agent.prompt import SUMMARYZER_INSTRUCTION

    names = {getattr(tool, "__name__", None) for tool in summaryzer_agent.tools}
    assert {"save_document", "list_documents", "load_document"} <= names
    assert "# Dokumente speichern und laden" in SUMMARYZER_INSTRUCTION
    assert "Never save on your" in SUMMARYZER_INSTRUCTION

    workflow = review.build_review_workflow(summarizer_model=FakeLlm(answers=["x"], requests=[]))
    nodes = {e.to_node.name: e.to_node for e in workflow.graph.edges}
    assert isinstance(nodes["critique_agent"], RemoteA2aAgent)  # only A2A text, no tools, no bucket
    summarizer_tools = asyncio.run(nodes["review_summarizer"].canonical_tools())
    assert [tool.name for tool in summarizer_tools] == ["okf_search", "okf_read"]  # no artifact access
