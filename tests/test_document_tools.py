"""save_document (Lecture 4): Markdown/PDF as ADK artifacts, without GCP and without LLM.

The tools run with a real ADK ToolContext over InMemoryArtifactService.
"""

import asyncio
from io import BytesIO

import pytest
from pypdf import PdfReader

APP = "test_app"
USER = "user-1"


def make_context(artifacts=None, sessions=None, session_id=None, user_id=USER):
    """A real ToolContext for one session (new session unless *session_id* is given)."""
    from google.adk.agents import LlmAgent
    from google.adk.agents.invocation_context import InvocationContext
    from google.adk.artifacts import InMemoryArtifactService
    from google.adk.sessions import InMemorySessionService
    from google.adk.tools.tool_context import ToolContext

    artifacts = artifacts or InMemoryArtifactService()
    sessions = sessions or InMemorySessionService()
    session = asyncio.run(sessions.create_session(app_name=APP, user_id=user_id, session_id=session_id))
    invocation = InvocationContext(
        invocation_id="inv-1",
        agent=LlmAgent(name="test_agent"),
        session=session,
        session_service=sessions,
        artifact_service=artifacts,
    )
    return ToolContext(invocation), artifacts, sessions


def save(ctx, **kwargs):
    from app.context.artifacts.document_tools import save_document

    return asyncio.run(save_document(tool_context=ctx, **kwargs))


def pdf_text(data: bytes) -> str:
    return "\n".join(page.extract_text() for page in PdfReader(BytesIO(data)).pages)


MARKDOWN = """# Zusammenfassung für Zürich

Ein Absatz mit **fett** und *kursiv*. Umlaute: äöü ÄÖÜ ß, € und „Anführungszeichen“.

- Punkt eins
- Punkt zwei

1. erstens
2. zweitens
"""


def test_save_markdown_as_utf8_artifact():
    ctx, artifacts, _ = make_context()
    result = save(ctx, content=MARKDOWN, filename="Zusammenfassung Klima", format="md")

    assert result == {
        "status": "ok",
        "filename": "Zusammenfassung_Klima.md",
        "version": 0,
        "mime_type": "text/markdown",
        "size_bytes": len(MARKDOWN.encode("utf-8")),
    }
    part = asyncio.run(ctx.load_artifact("Zusammenfassung_Klima.md"))
    assert part.inline_data.mime_type == "text/markdown"
    assert part.inline_data.data.decode("utf-8") == MARKDOWN
    # ADK records the save in the event actions of the tool call.
    assert ctx.actions.artifact_delta == {"Zusammenfassung_Klima.md": 0}


def test_save_pdf_with_unicode_text_and_structure():
    ctx, _, _ = make_context()
    result = save(ctx, content=MARKDOWN, filename="bericht.md", format="pdf")

    assert result["status"] == "ok"
    assert result["filename"] == "bericht.pdf"
    assert result["mime_type"] == "application/pdf"
    part = asyncio.run(ctx.load_artifact("bericht.pdf"))
    data = part.inline_data.data
    assert data.startswith(b"%PDF-")
    assert result["size_bytes"] == len(data)
    text = pdf_text(data)
    for expected in ("Zusammenfassung für Zürich", "äöü ÄÖÜ ß", "€", "„Anführungszeichen“", "Punkt zwei", "2. zweitens"):
        assert expected in text


def test_pdf_ignores_raw_html_and_images():
    from app.context.artifacts.document_rendering import markdown_to_html, render_pdf

    html = markdown_to_html('<img src="C:/Windows/win.ini"> ![x](secret.png) <script>x</script>')
    assert "<img" not in html and "<script" not in html
    assert "&lt;img" in html
    assert "Text" in pdf_text(render_pdf("Text <img src='file:///etc/passwd'>"))


def test_versioning_same_name_gives_version_0_and_1():
    ctx, _, _ = make_context()
    first = save(ctx, content="Version eins", filename="notiz", format="md")
    second = save(ctx, content="Version zwei", filename="notiz", format="md")

    assert (first["version"], second["version"]) == (0, 1)
    latest = asyncio.run(ctx.load_artifact("notiz.md"))
    original = asyncio.run(ctx.load_artifact("notiz.md", version=0))
    assert latest.inline_data.data == b"Version zwei"
    assert original.inline_data.data == b"Version eins"


def test_user_scope_survives_a_new_session_session_scope_does_not():
    ctx1, artifacts, sessions = make_context()
    assert save(ctx1, content="Für später", filename="merken", format="md", scope="user")["filename"] == "user:merken.md"
    save(ctx1, content="Nur hier", filename="temp", format="md")

    ctx2, _, _ = make_context(artifacts, sessions)
    assert asyncio.run(ctx2.list_artifacts()) == ["user:merken.md"]
    assert asyncio.run(ctx2.load_artifact("user:merken.md")).inline_data.data == "Für später".encode()
    assert asyncio.run(ctx2.load_artifact("temp.md")) is None
    assert sorted(asyncio.run(ctx1.list_artifacts())) == ["temp.md", "user:merken.md"]


@pytest.mark.parametrize(
    ("filename", "format", "expected"),
    [
        ("../../geheim", "md", "geheim.md"),
        ("user:fremd", "md", "fremd.md"),  # the prefix comes only from scope
        ("Bericht (final).txt", "pdf", "Bericht_final.pdf"),
        ("", "md", "document.md"),
    ],
)
def test_filename_is_sanitized_and_extension_enforced(filename, format, expected):
    ctx, _, _ = make_context()
    assert save(ctx, content="x", filename=filename, format=format)["filename"] == expected


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"content": "   ", "format": "md"}, "empty"),
        ({"content": "x", "format": "docx"}, "format"),
        ({"content": "x", "format": "md", "scope": "global"}, "scope"),
        ({"content": "x" * 200_001, "format": "md"}, "exceeds"),
    ],
)
def test_invalid_input_returns_error_dict(kwargs, message):
    ctx, artifacts, _ = make_context()
    result = save(ctx, filename="doc", **kwargs)
    assert result["status"] == "error"
    assert message in result["message"]
    assert asyncio.run(ctx.list_artifacts()) == []


def test_storage_failure_returns_error_dict(monkeypatch):
    from google.adk.artifacts import InMemoryArtifactService

    async def broken(self, **kwargs):
        raise RuntimeError("bucket unavailable")

    monkeypatch.setattr(InMemoryArtifactService, "save_artifact", broken)
    ctx, _, _ = make_context()
    result = save(ctx, content="x", filename="doc", format="md")
    assert result == {"status": "error", "message": "The document could not be saved. Try again later."}


def test_tool_declaration_describes_parameters_for_the_llm():
    from google.adk.tools import FunctionTool
    from app.context.artifacts.document_tools import save_document

    declaration = FunctionTool(save_document)._get_declaration()
    schema = declaration.parameters_json_schema
    assert declaration.name == "save_document"
    assert "explicitly asks to save" in declaration.description
    assert set(schema["required"]) == {"content", "filename", "format"}
    assert "tool_context" not in schema["properties"]
    assert schema["properties"]["format"]["enum"] == ["md", "pdf"]
    assert schema["properties"]["scope"]["enum"] == ["session", "user"]
    assert schema["properties"]["scope"]["default"] == "session"
    assert all(prop.get("description") for prop in schema["properties"].values())


# ── list_documents / load_document (Schritt 4) ───────────────────────────


def call(tool, ctx, **kwargs):
    from app.context.artifacts import document_tools

    return asyncio.run(getattr(document_tools, tool)(tool_context=ctx, **kwargs))


def test_list_documents_shows_session_and_user_documents_with_metadata():
    ctx1, artifacts, sessions = make_context()
    save(ctx1, content="alt", filename="merken", format="md", scope="user")
    save(ctx1, content="neu", filename="merken", format="md", scope="user")
    save(ctx1, content=MARKDOWN, filename="bericht", format="pdf")

    result = call("list_documents", ctx1)
    assert result["status"] == "ok"
    assert result["count"] == 2
    by_name = {doc["filename"]: doc for doc in result["documents"]}
    assert by_name["user:merken.md"]["scope"] == "user"
    assert by_name["user:merken.md"]["latest_version"] == 1
    assert by_name["user:merken.md"]["mime_type"] == "text/markdown"
    assert by_name["user:merken.md"]["source"] == "save_document"
    assert by_name["bericht.pdf"]["scope"] == "session"
    assert by_name["bericht.pdf"]["mime_type"] == "application/pdf"
    assert by_name["bericht.pdf"]["saved_at"].startswith("20")

    ctx2, _, _ = make_context(artifacts, sessions)
    assert [doc["filename"] for doc in call("list_documents", ctx2)["documents"]] == ["user:merken.md"]


def test_list_documents_empty():
    ctx, _, _ = make_context()
    result = call("list_documents", ctx)
    assert result["now"].startswith("20")
    assert {k: v for k, v in result.items() if k != "now"} == {"status": "ok", "count": 0, "documents": []}


def test_load_markdown_latest_and_specific_version():
    ctx, _, _ = make_context()
    save(ctx, content="Version eins", filename="notiz", format="md")
    save(ctx, content="Version zwei", filename="notiz", format="md")

    latest = call("load_document", ctx, filename="notiz.md")
    assert latest["status"] == "ok"
    assert (latest["version"], latest["text"], latest["truncated"]) == (1, "Version zwei", False)
    assert latest["mime_type"] == "text/markdown"
    first = call("load_document", ctx, filename="notiz.md", version=0)
    assert (first["version"], first["text"]) == (0, "Version eins")
    missing = call("load_document", ctx, filename="notiz.md", version=5)
    assert missing["status"] == "error" and "version 5" in missing["message"]


def test_load_pdf_extracts_text():
    ctx, _, _ = make_context()
    save(ctx, content=MARKDOWN, filename="bericht", format="pdf")

    result = call("load_document", ctx, filename="bericht.pdf")
    assert result["status"] == "ok"
    assert result["mime_type"] == "application/pdf"
    assert "Zusammenfassung für Zürich" in result["text"]
    assert "äöü ÄÖÜ ß" in result["text"]


def test_load_finds_user_document_in_new_session_also_without_prefix():
    ctx1, artifacts, sessions = make_context()
    save(ctx1, content="Zusammenfassung von gestern", filename="zusammenfassung", format="md", scope="user")
    save(ctx1, content="nur Session 1", filename="lokal", format="md")

    ctx2, _, _ = make_context(artifacts, sessions)
    for name in ("user:zusammenfassung.md", "zusammenfassung.md"):
        result = call("load_document", ctx2, filename=name)
        assert result["status"] == "ok"
        assert result["filename"] == "user:zusammenfassung.md"
        assert result["text"] == "Zusammenfassung von gestern"
    assert call("load_document", ctx2, filename="lokal.md")["status"] == "error"


def test_load_long_document_is_truncated_with_note():
    from app.context.artifacts.document_tools import MAX_LOAD_CHARS

    ctx, _, _ = make_context()
    long_text = "a" * (MAX_LOAD_CHARS + 500)
    save(ctx, content=long_text, filename="lang", format="md")

    result = call("load_document", ctx, filename="lang.md")
    assert result["truncated"] is True
    assert result["total_chars"] == MAX_LOAD_CHARS + 500
    assert len(result["text"]) == MAX_LOAD_CHARS
    assert "not loaded" in result["note"]


def test_load_uploaded_artifact_from_upload_path():
    """Uploads are stored by artifact_service_handler.save_upload and are loadable as well."""
    from app.context.artifacts.artifact_service_handler import ArtifactServiceHandler

    ctx, artifacts, _ = make_context()
    handler = ArtifactServiceHandler(artifacts)
    asyncio.run(handler.save_upload(app_name=APP, user_id=USER, session_id=ctx.session.id,
                                    name="Notizen.txt", data="Budget für Q3".encode()))
    assert call("list_documents", ctx)["documents"][0]["source"] == "upload"
    assert call("load_document", ctx, filename="Notizen.txt")["text"] == "Budget für Q3"


@pytest.mark.parametrize(
    ("filename", "version", "message"),
    [
        ("../other-session/notiz.md", None, "exactly as listed"),
        ("a\\b.md", None, "exactly as listed"),
        ("", None, "exactly as listed"),
        ("gibt-es-nicht.md", None, "list_documents"),
        ("notiz.md", -1, "0 or greater"),
    ],
)
def test_load_rejects_invalid_requests(filename, version, message):
    ctx, _, _ = make_context()
    save(ctx, content="x", filename="notiz", format="md")
    result = call("load_document", ctx, filename=filename, version=version)
    assert result["status"] == "error"
    assert message in result["message"]


def test_load_binary_document_is_an_error():
    from google.genai import types

    ctx, _, _ = make_context()
    asyncio.run(ctx.save_artifact("bild.png", types.Part.from_bytes(data=b"\x89PNG", mime_type="image/png")))
    result = call("load_document", ctx, filename="bild.png")
    assert result == {"status": "error", "message": "Documents of type image/png cannot be read as text."}


def test_list_and_load_declarations():
    from google.adk.tools import FunctionTool
    from app.context.artifacts.document_tools import list_documents, load_document

    assert FunctionTool(list_documents)._get_declaration().parameters_json_schema is None
    schema = FunctionTool(load_document)._get_declaration().parameters_json_schema
    assert schema["required"] == ["filename"]
    # The form depends on the API variant (google/adk/tools/function_tool.py `_api_variant`):
    # Gemini API → anyOf [integer, null]; Vertex / Agent Platform → integer + nullable.
    version = schema["properties"]["version"]
    assert version.get("anyOf") == [{"type": "integer"}, {"type": "null"}] or (
        version.get("type") == "integer" and version.get("nullable") is True
    )
    assert all(prop.get("description") for prop in schema["properties"].values())
