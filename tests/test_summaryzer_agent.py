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
    assert "zummaryzer_agent" in agent_ids

    with client.websocket_connect("/api/v1/ws/chat") as ws:
        assert ws.receive_json()["type"] == "agent_ready"
        ws.send_json({"action": "select_agent", "agent_id": "zummaryzer_agent"})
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
            app_name="zummaryzer_agent_app", user_id="user-12345", session_id=first_session
        ))
        assert old_session is None

    with client.websocket_connect("/api/v1/ws/chat") as ws:
        ws.receive_json()
        ws.send_json({"action": "select_agent", "agent_id": "zummaryzer_agent"})
        assert ws.receive_json()["session_id"] != first_session
