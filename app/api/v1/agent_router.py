"""Agent listing API – v1."""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query
from google.adk.errors.input_validation_error import InputValidationError
from fastapi.responses import Response
from pydantic import BaseModel

from app.agent_repo import list_agents
from app import config
from app.context.artifacts.artifact_service_handler import artifact_service_handler
from app.context.artifacts.filenames import display_filename, sanitize_filename
from app.context.memory.memory_bank_handler import memory_bank_handler
from app.context.rag.rag_engine_handler import rag_engine_handler
from app.handlers.session_handler import session_handler

agent_router = APIRouter(prefix="/api/v1", tags=["agents"])


@agent_router.get("/agents")
async def get_agents() -> dict:
    """Return all registered agents and the current default."""
    return {"agents": list_agents(), "default": config.DEFAULT_AGENT_ID}


def _artifact_session_id(agent_id: str, session_id: str | None) -> str | None:
    """The chat's session: given by the UI (document agents have a private session per
    connection that only the UI knows), otherwise the shared session of the agent."""
    return session_id or session_handler._agent_session_mapping.get(agent_id)


@agent_router.get("/artifacts")
async def get_artifacts(
    agent_id: str = Query(..., description="Agent ID"),
    session_id: str | None = Query(None, description="Session ID of the chat"),
) -> dict:
    """Return the artifact filenames of the session plus the user-scoped (``user:``) ones."""
    session_id = _artifact_session_id(agent_id, session_id)
    if not session_id:
        return {"artifacts": []}
    try:
        keys = await artifact_service_handler.service.list_artifact_keys(
            app_name=f"{agent_id}_app",
            user_id=config.USER_ID,
            session_id=session_id,
        )
    except InputValidationError:
        return {"artifacts": []}
    return {"artifacts": keys}


@agent_router.get("/artifacts/download")
async def download_artifact(
    agent_id: str = Query(..., description="Agent ID"),
    filename: str = Query(..., description="Artifact filename"),
    session_id: str | None = Query(None, description="Session ID of the chat"),
    version: int | None = Query(None, ge=0, description="Version; latest if omitted"),
) -> Response:
    """Download a single artifact by filename (latest version unless *version* is given)."""
    session_id = _artifact_session_id(agent_id, session_id)
    if not session_id:
        return Response(content="No session found", status_code=404)

    try:
        part = await artifact_service_handler.service.load_artifact(
            app_name=f"{agent_id}_app",
            user_id=config.USER_ID,
            session_id=session_id,
            filename=filename,
            version=version,
        )
    except InputValidationError:
        return Response(content="Invalid artifact request", status_code=400)
    if part is None:
        return Response(content="Artifact not found", status_code=404)

    if part.text:
        data = part.text.encode("utf-8")
        mime = "text/plain; charset=utf-8"
    elif part.inline_data and part.inline_data.data is not None:
        data = part.inline_data.data
        mime = part.inline_data.mime_type or "application/octet-stream"
    else:
        return Response(content="Artifact has no content", status_code=404)

    download_name = sanitize_filename(display_filename(filename))
    return Response(
        content=data,
        media_type=mime,
        headers={"Content-Disposition": f'attachment; filename="{download_name}"'},
    )


@agent_router.get("/memories")
async def get_memories(
    agent_id: str = Query(..., description="Agent ID"),
    query: str = Query("*", description="Search query for memory facts"),
) -> dict:
    """Return memory facts for the given agent's user scope."""
    app_name = f"{agent_id}_app"
    if memory_bank_handler.service is None:
        return {"memories": [], "error": "Memory bank not available"}
    try:
        result = await memory_bank_handler.service.search_memory(
            app_name=app_name,
            user_id=config.USER_ID,
            query=query,
        )
        facts = [
            {
                "text": entry.content.parts[0].text if entry.content and entry.content.parts else "",
                "timestamp": entry.timestamp or "",
            }
            for entry in (result.memories or [])
        ]
        return {"memories": facts}
    except Exception as e:
        return {"memories": [], "error": str(e)}


# ── RAG corpus management ───────────────────────────────────────────────


def require_rag_enabled() -> None:
    """404 unless ``RAG_ENABLED=true``: keeps the RAG API (and its costs) off by default."""
    if not config.RAG_ENABLED:
        raise HTTPException(status_code=404, detail="RAG engine disabled (set RAG_ENABLED=true)")


@agent_router.get("/rag/files", dependencies=[Depends(require_rag_enabled)])
async def get_rag_files() -> dict:
    """List all files in the RAG corpus. Never creates a corpus (only an import does)."""
    if not await asyncio.to_thread(lambda: rag_engine_handler.available):
        return {"files": [], "corpus": None, "error": "No RAG corpus yet: the first import creates one."}
    return {"files": await rag_engine_handler.list_files(), "corpus": rag_engine_handler.corpus_name}


class RagImportRequest(BaseModel):
    gcs_uris: list[str]


@agent_router.post("/rag/import", dependencies=[Depends(require_rag_enabled)])
async def import_rag_files(body: RagImportRequest) -> dict:
    """Import files from GCS URIs into the RAG corpus (creates the corpus if none exists)."""
    return await rag_engine_handler.import_files(body.gcs_uris)


@agent_router.delete("/rag/files", dependencies=[Depends(require_rag_enabled)])
async def delete_rag_file(
    file_name: str = Query(..., description="RAG file resource name"),
) -> dict:
    """Delete a file from the RAG corpus."""
    if not await asyncio.to_thread(lambda: rag_engine_handler.available):
        return {"status": "error", "message": "RAG engine not available"}
    return await rag_engine_handler.delete_file(file_name)
