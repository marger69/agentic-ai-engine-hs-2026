"""Agent tools to save, list and load documents as ADK artifacts (Markdown or PDF).

The tools use only ``tool_context`` (``google/adk/agents/context.py``): app, user and session
come from the invocation, so an agent cannot write into another user's or session's space.
"""

from datetime import datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

import structlog
from google.adk.tools.tool_context import ToolContext
from google.genai import types
from pydantic import Field

from app.context.artifacts.document_rendering import render_pdf
from app.context.artifacts.filenames import USER_PREFIX, sanitize_filename, scoped_filename
from app.context.artifacts.pdf_text import pdf_to_text

logger = structlog.get_logger(__name__)

MAX_DOCUMENT_CHARS = 200_000
MIME_TYPES: dict[str, str] = {"md": "text/markdown", "pdf": "application/pdf"}
# load_document returns at most this many characters: long texts dilute the model's
# attention (context rot) and cost tokens on every later turn of the session.
MAX_LOAD_CHARS = 20_000
MAX_LISTED_DOCUMENTS = 50
_TIMEZONE = ZoneInfo("Europe/Zurich")


async def save_document(
    content: Annotated[str, Field(description=(
        "The complete document text in Markdown: headings (#), paragraphs, lists (- or 1.), "
        "**bold**, *italic*. Exactly the text the user should get, nothing else."
    ))],
    filename: Annotated[str, Field(description=(
        "Short file name without folder, e.g. 'zusammenfassung-klimabericht'. "
        "Unsafe characters are replaced and the extension is set from format."
    ))],
    format: Annotated[Literal["md", "pdf"], Field(description=(
        "'md' for a Markdown file, 'pdf' for a PDF document."
    ))],
    tool_context: ToolContext,
    scope: Annotated[Literal["session", "user"], Field(description=(
        "'session' (default): only in this chat session. 'user': kept for the user across "
        "sessions, e.g. when the user wants to open it again later or tomorrow."
    ))] = "session",
) -> dict:
    """Save a document (e.g. a summary) as a downloadable Markdown or PDF file.

    Call this tool only when the user explicitly asks to save, store, export or download a
    text as a file, Markdown or PDF. Saving the same filename again creates a new version.
    Returns status, the stored filename (with 'user:' prefix for scope 'user'), the version
    (0 for the first save), the MIME type and the size in bytes.
    """
    try:
        if format not in MIME_TYPES:
            raise ValueError("format must be 'md' or 'pdf'.")
        if not content or not content.strip():
            raise ValueError("The document content is empty.")
        if len(content) > MAX_DOCUMENT_CHARS:
            raise ValueError(f"The document exceeds {MAX_DOCUMENT_CHARS:,} characters.")
        name = scoped_filename(sanitize_filename(filename, format), scope)
        title = sanitize_filename(filename, "").replace("_", " ")
        data = render_pdf(content, title=title) if format == "pdf" else content.encode("utf-8")
        mime_type = MIME_TYPES[format]
        version = await tool_context.save_artifact(
            filename=name,
            artifact=types.Part.from_bytes(data=data, mime_type=mime_type),
            custom_metadata={"source": "save_document"},
        )
    except ValueError as e:
        return {"status": "error", "message": str(e)}
    except Exception:
        logger.warning("save_document failed", filename=filename, format=format, exc_info=True)
        return {"status": "error", "message": "The document could not be saved. Try again later."}

    logger.info("Document saved", filename=name, version=version, mime_type=mime_type, size_bytes=len(data))
    return {
        "status": "ok",
        "filename": name,
        "version": version,
        "mime_type": mime_type,
        "size_bytes": len(data),
    }


def _saved_at(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, tz=_TIMEZONE).isoformat(timespec="minutes")


async def list_documents(tool_context: ToolContext) -> dict:
    """List the documents (artifacts) available to the user, newest first.

    Contains uploaded files and documents saved with save_document: those of this session
    and those saved for the user across sessions (filename starts with 'user:'). Call this
    before load_document when the user refers to a document without its exact filename,
    e.g. "my summary from yesterday". Each entry has filename, scope, latest_version,
    mime_type, saved_at (Europe/Zurich time) and source ('upload' or 'save_document');
    'now' is the current Europe/Zurich time for relative dates like "yesterday".
    """
    try:
        names = await tool_context.list_artifacts()
        documents = []
        for name in names[:MAX_LISTED_DOCUMENTS]:
            info = await tool_context.get_artifact_version(name)
            if info is None:
                continue
            documents.append({
                "filename": name,
                "scope": "user" if name.startswith(USER_PREFIX) else "session",
                "latest_version": info.version,
                "mime_type": info.mime_type,
                "saved_at": _saved_at(info.create_time),
                "source": info.custom_metadata.get("source"),
            })
    except Exception:
        logger.warning("list_documents failed", exc_info=True)
        return {"status": "error", "message": "The documents could not be listed. Try again later."}

    documents.sort(key=lambda item: item["saved_at"], reverse=True)
    result: dict = {"status": "ok", "now": _saved_at(datetime.now().timestamp()), "count": len(documents),
                    "documents": documents}
    if len(names) > MAX_LISTED_DOCUMENTS:
        result["note"] = f"Only the first {MAX_LISTED_DOCUMENTS} of {len(names)} documents are listed."
    return result


def _document_text(data: bytes | str | None, text: str | None, mime_type: str) -> str:
    """Plain text of a stored document: PDF via pypdf, text formats as UTF-8."""
    if text is not None:
        return text
    if data is None:
        raise ValueError("The document has no content.")
    if isinstance(data, str):
        return data
    if mime_type == "application/pdf" or data.startswith(b"%PDF-"):
        return pdf_to_text(data)
    if mime_type.startswith("text/") or mime_type in ("application/json", "application/xml"):
        return data.decode("utf-8", errors="replace")
    raise ValueError(f"Documents of type {mime_type} cannot be read as text.")


async def load_document(
    filename: Annotated[str, Field(description=(
        "Exact filename as returned by list_documents, e.g. 'user:zusammenfassung.pdf' or "
        "'notes.md'. A name without 'user:' is also found in the user scope."
    ))],
    tool_context: ToolContext,
    version: Annotated[int | None, Field(description=(
        "Version number from list_documents (0 = first save). Omit for the latest version."
    ))] = None,
) -> dict:
    """Load the text of a saved or uploaded document (Markdown, text or PDF).

    Use this when the user wants to continue working with an earlier document, e.g. "load my
    summary from yesterday and shorten it". PDF text is extracted. Long documents are cut to
    the first 20,000 characters; 'truncated' and 'total_chars' tell whether text is missing.
    """
    try:
        if not filename or "/" in filename or "\\" in filename:
            raise ValueError("Use a filename exactly as listed by list_documents.")
        if version is not None and version < 0:
            raise ValueError("version must be 0 or greater.")
        candidates = [filename]
        if not filename.startswith(USER_PREFIX):
            candidates.append(USER_PREFIX + filename)
        for name in candidates:
            info = await tool_context.get_artifact_version(name, version)
            if info is not None:
                break
        else:
            suffix = f" in version {version}" if version is not None else ""
            raise ValueError(f"No document named {filename!r}{suffix}. Call list_documents for the available names.")
        part = await tool_context.load_artifact(name, version=info.version)
        if part is None:
            raise ValueError(f"No document named {filename!r}.")
        mime_type = (part.inline_data.mime_type if part.inline_data else None) or info.mime_type or "text/plain"
        mime_type = mime_type.split(";", 1)[0].strip().lower()
        text = _document_text(part.inline_data.data if part.inline_data else None, part.text, mime_type)
    except ValueError as e:
        return {"status": "error", "message": str(e)}
    except Exception:
        logger.warning("load_document failed", filename=filename, exc_info=True)
        return {"status": "error", "message": "The document could not be loaded. Try again later."}

    truncated = len(text) > MAX_LOAD_CHARS
    result = {
        "status": "ok",
        "filename": name,
        "version": info.version,
        "mime_type": mime_type,
        "saved_at": _saved_at(info.create_time),
        "total_chars": len(text),
        "truncated": truncated,
        "text": text[:MAX_LOAD_CHARS],
    }
    if truncated:
        result["note"] = (
            f"Only the first {MAX_LOAD_CHARS:,} of {len(text):,} characters are included. "
            "Tell the user that the rest of the document was not loaded."
        )
    logger.info("Document loaded", filename=name, version=info.version, total_chars=len(text), truncated=truncated)
    return result
