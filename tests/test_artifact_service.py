"""Artifact service (Lecture 4): factory, filenames, uploads stored as session artifacts.

Runs without GCP and without LLM: tests/conftest.py sets ARTIFACT_SERVICE=memory.
"""

import pytest

from tests.test_summaryzer_agent import attachment, client, pdf_with_text  # noqa: F401 (fixture)


# ── Factory ──────────────────────────────────────────────────────────────


def test_factory_memory_is_default_in_tests():
    from google.adk.artifacts import InMemoryArtifactService
    from app.context.artifacts.artifact_service_handler import artifact_service_handler, create_artifact_service

    assert isinstance(create_artifact_service("memory"), InMemoryArtifactService)
    assert artifact_service_handler.backend == "memory"


def test_factory_gcs_uses_bucket_from_argument_or_config(monkeypatch):
    import google.auth
    from google.auth.credentials import AnonymousCredentials
    from google.adk.artifacts import GcsArtifactService
    from app import config
    from app.context.artifacts.artifact_service_handler import create_artifact_service

    monkeypatch.setattr(google.auth, "default", lambda *a, **k: (AnonymousCredentials(), "test-project"))
    monkeypatch.setattr(config, "ARTIFACT_BUCKET", "configured-bucket")

    service = create_artifact_service("gcs")
    assert isinstance(service, GcsArtifactService)
    assert service.bucket_name == "configured-bucket"
    assert create_artifact_service("GCS", bucket="other-bucket").bucket_name == "other-bucket"


def test_factory_rejects_missing_bucket_and_unknown_backend(monkeypatch):
    from app import config
    from app.context.artifacts.artifact_service_handler import create_artifact_service

    monkeypatch.setattr(config, "ARTIFACT_BUCKET", None)
    with pytest.raises(ValueError, match="ARTIFACT_BUCKET"):
        create_artifact_service("gcs")
    with pytest.raises(ValueError, match="Unknown ARTIFACT_SERVICE"):
        create_artifact_service("s3")


# ── Filenames ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("name", "extension", "expected"),
    [
        ("Meeting Notes (Q3).md", None, "Meeting_Notes_Q3.md"),
        ("Zusammenfassung für Müller.PDF", None, "Zusammenfassung_f_r_M_ller.pdf"),
        ("../../etc/passwd", None, "passwd"),
        ("C:\\Users\\x\\report.txt", None, "report.txt"),
        ("user:secret.md", None, "secret.md"),
        ("report.md", "pdf", "report.pdf"),
        ("report", ".md", "report.md"),
        ("...", "md", "document.md"),
        ("a/b:c*d?.md", None, "b_c_d.md"),
    ],
)
def test_sanitize_filename(name, extension, expected):
    from app.context.artifacts.filenames import sanitize_filename

    assert sanitize_filename(name, extension) == expected


def test_sanitize_filename_limits_length_and_keeps_extension():
    from app.context.artifacts.filenames import MAX_FILENAME_LENGTH, sanitize_filename

    result = sanitize_filename("x" * 300, "pdf")
    assert len(result) == MAX_FILENAME_LENGTH
    assert result.endswith(".pdf")


# ── Upload → session artifact → API ──────────────────────────────────────


def test_upload_is_stored_as_session_artifact_and_downloadable(client, monkeypatch):  # noqa: F811
    from app.handlers.agent_team_handler import AgentTeamHandler

    async def fake_stream(self, user_query, *, files=None):
        yield {"type": "final", "author": self.agent_id, "content": "Summary."}

    monkeypatch.setattr(AgentTeamHandler, "stream_agent_response", fake_stream)
    pdf = pdf_with_text("Key fact.")

    with client.websocket_connect("/api/v1/ws/chat") as ws:
        ws.receive_json()
        ws.send_json({"action": "select_agent", "agent_id": "summaryzer_agent"})
        session_id = ws.receive_json()["session_id"]

        for name, data in [("Meeting Notes.md", "Budget für Q3.".encode()), ("note.pdf", pdf), ("note.pdf", pdf)]:
            ws.send_json({"action": "message", "message": "Summarize.", "files": [attachment(name, data)]})
            assert ws.receive_json()["type"] == "final"
            assert ws.receive_json()["type"] == "done"

        query = {"agent_id": "summaryzer_agent", "session_id": session_id}
        listed = client.get("/api/v1/artifacts", params=query).json()["artifacts"]
        assert listed == ["Meeting_Notes.md", "note.pdf"]

        markdown = client.get("/api/v1/artifacts/download", params={**query, "filename": "Meeting_Notes.md"})
        assert markdown.status_code == 200
        assert markdown.headers["content-type"].startswith("text/markdown")
        assert markdown.content.decode("utf-8") == "Budget für Q3."

        # Second upload of the same name is version 1; both versions stay loadable.
        for version in (0, 1, None):
            params = {**query, "filename": "note.pdf"} | ({"version": version} if version is not None else {})
            response = client.get("/api/v1/artifacts/download", params=params)
            assert response.content == pdf
            assert response.headers["content-type"] == "application/pdf"
        missing = client.get("/api/v1/artifacts/download", params={**query, "filename": "note.pdf", "version": 2})
        assert missing.status_code == 404

        # Document agents have a private session: without session_id the API finds nothing.
        assert client.get("/api/v1/artifacts", params={"agent_id": "summaryzer_agent"}).json()["artifacts"] == []

        ws.send_json({"action": "new_session"})
        new_session = ws.receive_json()["session_id"]
        fresh = client.get("/api/v1/artifacts", params={**query, "session_id": new_session}).json()
        assert fresh["artifacts"] == []


def test_rejected_upload_is_not_stored(client):  # noqa: F811
    with client.websocket_connect("/api/v1/ws/chat") as ws:
        ws.receive_json()
        ws.send_json({"action": "select_agent", "agent_id": "summaryzer_agent"})
        session_id = ws.receive_json()["session_id"]
        ws.send_json({"action": "message", "files": [attachment("bad.pdf", b"not a pdf")]})
        assert ws.receive_json()["type"] == "error"

    listed = client.get("/api/v1/artifacts", params={"agent_id": "summaryzer_agent", "session_id": session_id})
    assert listed.json()["artifacts"] == []


def test_failed_artifact_save_does_not_block_the_summary(client, monkeypatch):  # noqa: F811
    from app.context.artifacts.artifact_service_handler import artifact_service_handler
    from app.handlers.agent_team_handler import AgentTeamHandler

    async def broken_save(self, **kwargs):
        raise RuntimeError("bucket unavailable")

    async def fake_stream(self, user_query, *, files=None):
        yield {"type": "final", "author": self.agent_id, "content": "Summary."}

    # The ADK services are pydantic models: patch the class, not the instance.
    monkeypatch.setattr(type(artifact_service_handler.service), "save_artifact", broken_save)
    monkeypatch.setattr(AgentTeamHandler, "stream_agent_response", fake_stream)

    with client.websocket_connect("/api/v1/ws/chat") as ws:
        ws.receive_json()
        ws.send_json({"action": "select_agent", "agent_id": "summaryzer_agent"})
        ws.receive_json()
        ws.send_json({"action": "message", "files": [attachment("notes.md", b"text")]})
        assert ws.receive_json()["content"] == "Summary."
        assert ws.receive_json()["type"] == "done"


def test_document_agents_show_the_artifacts_tab(client):  # noqa: F811
    agents = {item["id"]: item for item in client.get("/api/v1/agents").json()["agents"]}
    assert agents["summaryzer_agent"]["has_artifacts"]
    assert agents["summary_review_agent"]["has_artifacts"]
