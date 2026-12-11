"""Retrieval tool over the Vertex AI RAG Engine corpus (Agent Platform ``client.rag``).

Why a FunctionTool and not ADK's ``VertexAiRagRetrieval``: for Gemini models that tool adds
Gemini's *built-in* retrieval to the request. The Summarizer also has many function tools,
and built-in tools are kept apart from them in this repo (google_search and url_context run
in their own AgentTool for the same reason). The built-in tool also reports sources only as
grounding metadata, while this tool returns each chunk with its file name and URI, so the
agent can cite them like the OKF doc_ids.

RAG complements OKF: OKF (knowledge/) holds the team's rules for summaries, the RAG corpus
holds documents to search and summarize (sample corpus: data/rag_corpus/).

The tool is only given to an agent when ``RAG_ENABLED=true`` (see :func:`rag_tools`).
Building the agent never calls the RAG API: the corpus is resolved on the first search.
"""

from __future__ import annotations

import asyncio

import structlog
from agentplatform import types
from google.adk.tools.function_tool import FunctionTool
from google.genai import types as genai_types

from app import config
from app.context.rag import rag_engine_handler as rag_module
from app.context.rag.rag_engine_handler import rag_engine_handler

logger = structlog.get_logger(__name__)

DEFAULT_TOP_K = 5
MAX_TOP_K = 10
MAX_CHUNK_CHARS = 2_000  # a chunk is ~1024 tokens of import config; cap what reaches the model


def _retrieve_sync(corpus: str, query: str, top_k: int) -> list[dict]:
    response = rag_module._rag().retrieve_contexts(
        vertex_rag_store=genai_types.VertexRagStore(
            rag_resources=[genai_types.VertexRagStoreRagResource(rag_corpus=corpus)],
        ),
        query=types.RagQuery(text=query, similarity_top_k=top_k),
    )
    contexts = (response.contexts.contexts if response.contexts else None) or []
    return [
        {
            "source": ctx.source_display_name or (ctx.source_uri or "").rsplit("/", 1)[-1] or "unknown",
            "source_uri": ctx.source_uri,
            "score": ctx.score,
            "text": (ctx.text or "")[:MAX_CHUNK_CHARS],
        }
        for ctx in contexts
        if ctx.text
    ]


async def rag_search(query: str, top_k: int = DEFAULT_TOP_K) -> dict:
    """Search the document archive (Vertex AI RAG Engine corpus) for passages about a topic.

    Use it when the user asks about content of the stored document archive (e.g. meeting
    minutes, contracts, technical documentation, e-mails, news, papers of the project), or
    wants such a document found or summarized, and the document was not uploaded or pasted.
    Not for the team's summary rules: those are in the OKF knowledge base (okf_search).

    Args:
        query: What to look for, as a short natural-language question or keywords.
        top_k: Number of passages to return (1-10, default 5).

    Returns:
        status "ok" with "results": passages, each with "source" (file name), "source_uri",
        "score" and "text"; or status "error" with "message".
    """
    query = (query or "").strip()
    if not query:
        return {"status": "error", "message": "Empty query."}
    if not config.RAG_ENABLED:
        return {"status": "error", "message": "RAG Engine is disabled (RAG_ENABLED is not true)."}
    top_k = max(1, min(int(top_k or DEFAULT_TOP_K), MAX_TOP_K))
    corpus = await asyncio.to_thread(lambda: rag_engine_handler.corpus_name)
    if not corpus:
        return {"status": "error", "message": "RAG corpus not available."}
    try:
        results = await asyncio.to_thread(_retrieve_sync, corpus, query, top_k)
    except Exception as exc:  # network, permission, quota: report instead of failing the turn
        logger.warning("rag_search failed", query=query, error=str(exc))
        return {"status": "error", "message": f"RAG search failed: {exc}"}
    logger.info("rag_search", query=query, hits=len(results), sources=[r["source"] for r in results])
    return {"status": "ok", "query": query, "results": results}


def rag_tools() -> list[FunctionTool]:
    """The RAG tools for an agent: ``[rag_search]`` if ``RAG_ENABLED=true``, else none."""
    return [FunctionTool(rag_search)] if config.RAG_ENABLED else []
