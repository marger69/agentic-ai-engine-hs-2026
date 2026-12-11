"""RAG engine handler – manages an Agent Platform RAG corpus for document retrieval.

Disabled unless ``RAG_ENABLED=true``. Without the flag it never calls the RAG API. With it,
reading (listing files, rag_search) only *finds* a corpus: ``RAG_CORPUS``, else the one named
``agentic-ai-engineering-rag``. Only an import *creates* one when none exists, because a new
corpus in Spanner mode starts a billed Spanner instance; opening the sidebar tab or a search
must never do that.
Provides helpers for importing files and listing documents.

Uses the ``agentplatform`` client (``client.rag``), which replaces the
deprecated ``vertexai.preview.rag`` module.
"""

from __future__ import annotations

import asyncio
import threading
from functools import cache

import agentplatform
import structlog
from agentplatform import types
from google.genai import types as genai_types

from app import config

logger = structlog.get_logger(__name__)

_DISPLAY_NAME = "agentic-ai-engineering-rag"


@cache
def _rag():
    """Return the RAG API module bound to ``RAG_LOCATION`` (RAG Engine is regional)."""
    client = agentplatform.Client(
        project=config.GOOGLE_CLOUD_PROJECT,
        location=config.RAG_LOCATION,
    )
    return client.rag


def _find_corpus() -> str | None:
    """Return the configured or existing corpus (by display name), never create one."""
    if config.RAG_CORPUS:
        logger.info("Using configured RAG corpus", rag_corpus=config.RAG_CORPUS)
        return config.RAG_CORPUS

    if not config.USE_ENTERPRISE:
        logger.info("RAG disabled (GOOGLE_GENAI_USE_ENTERPRISE=FALSE)")
        return None

    try:
        rag = _rag()
        # Look for an existing corpus with our display name (paginated).
        page_token = None
        while True:
            page = rag.list_corpora(config=types.ListRagCorporaConfig(page_token=page_token))
            for corpus in page.rag_corpora or []:
                if corpus.display_name == _DISPLAY_NAME:
                    logger.info(
                        "Found existing RAG corpus",
                        corpus_name=corpus.name,
                        display_name=corpus.display_name,
                    )
                    return corpus.name
            page_token = page.next_page_token
            if not page_token:
                break
    except Exception:
        logger.warning("RAG corpus lookup failed - running without RAG", exc_info=True)
        return None
    logger.info("No RAG corpus found (created only by an import)", display_name=_DISPLAY_NAME)
    return None


def _create_corpus() -> str | None:
    """Create the corpus in ``RAG_LOCATION`` (in Spanner mode billed even without queries)."""
    if not config.USE_ENTERPRISE:
        return None
    try:
        logger.info("Creating RAG corpus", display_name=_DISPLAY_NAME)
        corpus = _rag().create_corpus(
            rag_corpus=types.RagCorpus(
                display_name=_DISPLAY_NAME,
                vector_db_config=types.RagVectorDbConfig(
                    rag_embedding_model_config=types.RagEmbeddingModelConfig(
                        vertex_prediction_endpoint=types.RagEmbeddingModelConfigVertexPredictionEndpoint(
                            endpoint=config.publisher_model(
                                config.RAG_EMBEDDING_MODEL, location=config.RAG_LOCATION
                            ),
                        ),
                    ),
                ),
            ),
        )
        logger.info("Created RAG corpus", corpus_name=corpus.name)
        return corpus.name
    except Exception:
        logger.warning("RAG corpus creation failed - running without RAG", exc_info=True)
        return None


class RagEngineHandler:
    """Provides the RAG corpus for document retrieval.

    Lazy and best-effort. ``corpus_name`` / ``available`` only look the corpus up; a found
    corpus is cached, a missing one is looked up again next time (an import, also from
    scripts/rag_import_sample_corpus.py, may have created it). ``ensure_corpus`` creates one
    and is only called by an import.
    """

    def __init__(self) -> None:
        self._corpus_name: str | None = None
        self._lock = threading.Lock()

    def _resolve(self, create: bool) -> str | None:
        if self._corpus_name is not None:
            return self._corpus_name
        if not config.RAG_ENABLED:
            return None
        with self._lock:
            if self._corpus_name is None:  # double-check after acquiring the lock
                try:
                    self._corpus_name = _find_corpus() or (_create_corpus() if create else None)
                except Exception:
                    logger.warning("RAG engine init failed", exc_info=True)
            return self._corpus_name

    @property
    def corpus_name(self) -> str | None:
        """Full resource name of the RAG corpus, or ``None`` (never creates one)."""
        return self._resolve(create=False)

    @property
    def available(self) -> bool:
        return self.corpus_name is not None

    def ensure_corpus(self) -> str | None:
        """The corpus, created if none exists (billed in Spanner mode): for imports only."""
        return self._resolve(create=True)

    def _import_files_sync(self, gcs_uris: list[str]) -> dict:
        """Synchronous implementation of file import."""
        response = _rag().import_files(
            name=self._corpus_name,
            import_config=types.ImportRagFilesConfig(
                gcs_source=genai_types.GcsSource(uris=gcs_uris),
                rag_file_transformation_config=types.RagFileTransformationConfig(
                    rag_file_chunking_config=types.RagFileChunkingConfig(
                        fixed_length_chunking=types.RagFileChunkingConfigFixedLengthChunking(
                            chunk_size=1024,
                            chunk_overlap=200,
                        ),
                    ),
                ),
            ),
        )
        imported = response.imported_rag_files_count or 0
        logger.info(
            "Files imported into RAG corpus",
            corpus=self._corpus_name,
            imported=imported,
            failed=response.failed_rag_files_count or 0,
        )
        return {
            "status": "ok",
            "imported_count": imported,
        }

    async def import_files(self, gcs_uris: list[str]) -> dict:
        """Import files from GCS URIs into the corpus.

        Args:
            gcs_uris: List of ``gs://bucket/path`` URIs. The bucket must
                belong to ``GOOGLE_CLOUD_PROJECT``.

        Returns:
            A summary dict with status and imported count.
        """
        if await asyncio.to_thread(self.ensure_corpus) is None:
            return {"status": "error", "message": "RAG corpus not available"}
        try:
            return await asyncio.to_thread(self._import_files_sync, gcs_uris)
        except Exception as e:
            logger.error("Failed to import files", error=str(e))
            return {"status": "error", "message": str(e)}

    def _upload_file_sync(self, path: str, display_name: str) -> dict:
        """Synchronous implementation of a direct file upload."""
        rag_file = _rag().upload_file(
            corpus_name=self._corpus_name,
            path=path,
            display_name=display_name,
            upload_rag_file_config=types.UploadRagFileConfig(
                rag_file_transformation_config=types.RagFileTransformationConfig(
                    rag_file_chunking_config=types.RagFileChunkingConfig(
                        fixed_length_chunking=types.RagFileChunkingConfigFixedLengthChunking(
                            chunk_size=1024,
                            chunk_overlap=200,
                        ),
                    ),
                ),
            ),
        )
        logger.info("Uploaded file into RAG corpus", corpus=self._corpus_name, file=rag_file.name)
        return {"status": "ok", "name": rag_file.name}

    async def upload_file(self, path: str, display_name: str) -> dict:
        """Upload a local file straight into the corpus (no Cloud Storage, no bucket IAM).

        Creates the corpus if none exists, like ``import_files``.
        """
        if await asyncio.to_thread(self.ensure_corpus) is None:
            return {"status": "error", "message": "RAG corpus not available"}
        try:
            return await asyncio.to_thread(self._upload_file_sync, path, display_name)
        except Exception as e:
            logger.error("Failed to upload file", error=str(e))
            return {"status": "error", "message": str(e)}

    def _list_files_sync(self) -> list[dict]:
        """Synchronous implementation of file listing (paginated)."""
        rag = _rag()
        files: list[dict] = []
        page_token = None
        while True:
            page = rag.list_files(
                name=self._corpus_name,
                config=types.ListRagFilesConfig(page_token=page_token),
            )
            files.extend(
                {
                    "name": f.name,
                    "display_name": f.display_name,
                    "size_bytes": f.size_bytes,
                    "create_time": f.create_time.isoformat() if f.create_time else None,
                    "source_uri": (f.gcs_source.uris or [None])[0] if f.gcs_source else None,
                }
                for f in page.rag_files or []
            )
            page_token = page.next_page_token
            if not page_token:
                return files

    async def list_files(self) -> list[dict]:
        """List files currently in the corpus."""
        if not self.available:
            return []
        try:
            return await asyncio.to_thread(self._list_files_sync)
        except Exception as e:
            logger.error("Failed to list RAG files", error=str(e))
            return []

    def _delete_file_sync(self, file_name: str) -> dict:
        """Synchronous implementation of file deletion."""
        _rag().delete_file(name=file_name)
        logger.info("Deleted RAG file", file_name=file_name)
        return {"status": "ok"}

    async def delete_file(self, file_name: str) -> dict:
        """Delete a file from the corpus by resource name."""
        if not self.available:
            return {"status": "error", "message": "RAG corpus not available"}
        try:
            return await asyncio.to_thread(self._delete_file_sync, file_name)
        except Exception as e:
            logger.error("Failed to delete RAG file", error=str(e))
            return {"status": "error", "message": str(e)}


# ---------------------------------------------------------------------------
# Singleton
# ---------------------------------------------------------------------------

rag_engine_handler = RagEngineHandler()
