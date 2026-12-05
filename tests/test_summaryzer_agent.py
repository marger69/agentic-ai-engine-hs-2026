import asyncio
import base64
from io import BytesIO

import pytest
from fpdf import FPDF
from pypdf import PdfWriter

def attachment(name, data):
    return {"name": name, "data": base64.b64encode(data).decode("ascii")}


def pdf_with_text(text):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(text=text)
    return bytes(pdf.output())


@pytest.fixture
def extract_document(monkeypatch):
    monkeypatch.setenv("GOOGLE_GENAI_USE_ENTERPRISE", "FALSE")
    monkeypatch.setenv("SESSION_BACKEND", "IN_MEMORY")
    from app.agent_repo.summaryzer_agent.documents import extract_document

    return extract_document


def test_extracts_utf8_text_and_pdf(extract_document):
    text = "Important facts: three items."
    for name, data in [
        ("notes.txt", text.encode()),
        ("notes.MD", text.encode()),
        ("notes.pdf", pdf_with_text(text)),
    ]:
        result = extract_document([attachment(name, data)])
        assert text in result[0]["data"].decode("utf-8")
        assert result[0]["mime"] == "text/plain"
        assert result[0]["name"] == name


@pytest.mark.parametrize(
    ("files", "error"),
    [
        ([attachment("notes.exe", b"hello")], "Unsupported file type"),
        ([attachment("notes.txt", b"")], "empty"),
        ([attachment("notes.txt", b"\xff")], "UTF-8"),
        ([attachment("notes.txt", b"a\x00b")], "not a valid text"),
        ([attachment("notes.pdf", b"not a pdf")], "valid PDF"),
        ([{"name": "notes.txt", "data": "%%%"}], "Invalid file data"),
        ([attachment("notes.txt", b"x" * (2 * 1024 * 1024 + 1))], "too large"),
        ([attachment("notes.txt", b"x" * 200_001)], "200,000"),
        ([attachment("one.txt", b"x"), attachment("two.txt", b"y")], "exactly one"),
    ],
)
def test_rejects_invalid_files(extract_document, files, error):
    with pytest.raises(ValueError, match=error):
        extract_document(files)


def test_rejects_encrypted_and_scanned_pdfs(extract_document):
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    blank = BytesIO()
    writer.write(blank)
    with pytest.raises(ValueError, match="No readable text"):
        extract_document([attachment("blank.pdf", blank.getvalue())])

    writer.encrypt("password")
    encrypted = BytesIO()
    writer.write(encrypted)
    with pytest.raises(ValueError, match="Password-protected"):
        extract_document([attachment("protected.pdf", encrypted.getvalue())])


def test_rejects_pdf_with_too_many_pages(extract_document):
    writer = PdfWriter()
    for _ in range(51):
        writer.add_blank_page(width=100, height=100)
    pdf = BytesIO()
    writer.write(pdf)
    with pytest.raises(ValueError, match="50 pages"):
        extract_document([attachment("long.pdf", pdf.getvalue())])


@pytest.mark.parametrize(
    ("tool_name", "built_in"),
    [("google_search_agent", "google_search"), ("url_context_agent", "url_context")],
)
def test_web_tools_use_separate_model_requests(monkeypatch, tool_name, built_in):
    from google.adk.models import Gemini
    from google.adk.models.llm_response import LlmResponse
    from google.adk.runners import InMemoryRunner
    from google.genai import types
    from app.agent_repo.summaryzer_agent import summaryzer_agent

    requests = []

    async def fake_generate(self, llm_request, stream=False):
        tools = llm_request.config.tools or []
        requests.append(tools)
        if len(requests) == 1:
            assert not any(tool.google_search or tool.url_context for tool in tools)
            names = [
                declaration.name
                for tool in tools
                for declaration in tool.function_declarations or []
            ]
            assert {tool_name, "load_web_page"} <= set(names)
            part = types.Part(
                function_call=types.FunctionCall(
                    name=tool_name, args={"request": "Analyze https://example.com"}
                )
            )
        elif len(requests) == 2:
            assert any(getattr(tool, built_in) is not None for tool in tools)
            assert not any(tool.function_declarations for tool in tools)
            part = types.Part(text="Source: https://example.com")
        else:
            part = types.Part(text="Summary: https://example.com")
        yield LlmResponse(content=types.Content(role="model", parts=[part]))

    monkeypatch.setattr(Gemini, "generate_content_async", fake_generate)

    async def run():
        runner = InMemoryRunner(agent=summaryzer_agent, app_name="test")
        session = await runner.session_service.create_session(app_name="test", user_id="user")
        events = [
            event async for event in runner.run_async(
                user_id="user",
                session_id=session.id,
                new_message=types.Content(
                    role="user", parts=[types.Part(text="Summarize https://example.com")]
                ),
            )
        ]
        assert events[-1].content.parts[0].text == "Summary: https://example.com"

    asyncio.run(run())
    assert len(requests) == 3


def test_load_web_page_fallback_has_parser_dependencies(monkeypatch):
    from google.adk.tools import load_web_page

    monkeypatch.setattr(
        load_web_page, "_fetch_content",
        lambda url: b"<html><body><p>Important facts from the page.</p></body></html>",
    )
    assert "Important facts from the page." in load_web_page.load_web_page(
        "https://example.com"
    )


@pytest.fixture
def client(monkeypatch):
    import google.auth
    from google.auth.credentials import AnonymousCredentials

    monkeypatch.setattr(
        google.auth, "default", lambda *args, **kwargs: (AnonymousCredentials(), "test-project")
    )
    monkeypatch.setenv("GOOGLE_GENAI_USE_ENTERPRISE", "FALSE")
    monkeypatch.setenv("SESSION_BACKEND", "IN_MEMORY")
    from app import config
    monkeypatch.setattr(config, "USE_ENTERPRISE", False)
    monkeypatch.setattr(config, "SESSION_BACKEND", "IN_MEMORY")
    from fastapi.testclient import TestClient
    from app.api.fastapi_app import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


def test_agent_chat_upload_and_private_session(client, monkeypatch):
    from google.adk.sessions import InMemorySessionService
    from app.handlers.agent_team_handler import AgentTeamHandler

    received = []

    async def fake_stream(self, user_query, *, files=None):
        received.append((user_query, files, self))
        yield {"type": "final", "author": self.agent_id, "content": "A concise summary."}

    monkeypatch.setattr(AgentTeamHandler, "stream_agent_response", fake_stream)
    agent_ids = [item["id"] for item in client.get("/api/v1/agents").json()["agents"]]
    assert "summaryzer_agent" in agent_ids

    with client.websocket_connect("/api/v1/ws/chat") as ws:
        assert ws.receive_json()["type"] == "agent_ready"
        ws.send_json({"action": "select_agent", "agent_id": "summaryzer_agent"})
        first_session = ws.receive_json()["session_id"]

        ws.send_json({"action": "message", "message": "Summarize: important facts."})
        assert ws.receive_json()["content"] == "A concise summary."
        assert ws.receive_json()["type"] == "done"
        assert received[-1][:2] == ("Summarize: important facts.", [])
        handler = received[-1][2]
        assert isinstance(handler.runner.session_service, InMemorySessionService)
        assert not handler.runner.app.plugins

        ws.send_json({"action": "message", "files": [attachment("note.pdf", pdf_with_text("Key fact."))]})
        assert ws.receive_json()["type"] == "final"
        assert ws.receive_json()["type"] == "done"
        assert b"Key fact." in received[-1][1][0]["data"]

        ws.send_json({"action": "message", "files": [attachment("bad.pdf", b"bad")]})
        assert ws.receive_json()["type"] == "error"
        assert len(received) == 2

        ws.send_json({"action": "new_session"})
        assert ws.receive_json()["session_id"] != first_session
        old_session = asyncio.run(handler.runner.session_service.get_session(
            app_name="summaryzer_agent_app", user_id="user-12345", session_id=first_session
        ))
        assert old_session is None

    with client.websocket_connect("/api/v1/ws/chat") as ws:
        ws.receive_json()
        ws.send_json({"action": "select_agent", "agent_id": "summaryzer_agent"})
        assert ws.receive_json()["session_id"] != first_session


def test_uploaded_document_reaches_model_request(client, monkeypatch):
    """Upload via WebSocket → extraction → Content → the request sent to the LLM."""
    from google.adk.models import Gemini
    from google.adk.models.llm_response import LlmResponse
    from google.genai import types

    model_texts = []

    async def fake_generate(self, llm_request, stream=False):
        model_texts.append([
            part.text
            for content in llm_request.contents
            for part in content.parts or []
            if part.text
        ])
        yield LlmResponse(
            content=types.Content(role="model", parts=[types.Part(text="Summary of the notes.")])
        )

    monkeypatch.setattr(Gemini, "generate_content_async", fake_generate)

    with client.websocket_connect("/api/v1/ws/chat") as ws:
        ws.receive_json()
        ws.send_json({"action": "select_agent", "agent_id": "summaryzer_agent"})
        ws.receive_json()
        ws.send_json({
            "action": "message",
            "message": "Summarize in one sentence.",
            "files": [attachment("meeting-notes.md", b"Budget approved for Q3.")],
        })
        reply = ws.receive_json()
        assert reply["type"] == "final"
        assert reply["content"] == "Summary of the notes."
        assert ws.receive_json()["type"] == "done"

    assert len(model_texts) == 1
    texts = model_texts[0]
    assert "[File: meeting-notes.md]\nBudget approved for Q3." in texts
    assert "Summarize in one sentence." in texts
