"""Artifact service handler – one ADK artifact service for the whole application.

``ARTIFACT_SERVICE=memory`` (default) keeps artifacts in the process; ``gcs`` stores them in
``ARTIFACT_BUCKET`` under ``{app}/{user}/{session}/{filename}/{version}`` (session scope) or
``user_documents/{user}/user/user:{filename}/{version}`` (user scope, shared by all agents, see
``shared_user_scope.py``).
"""

import structlog

from google.adk.artifacts import BaseArtifactService, GcsArtifactService, InMemoryArtifactService
from google.genai import types

from app import config
from app.context.artifacts.filenames import sanitize_filename
from app.context.artifacts.shared_user_scope import SharedUserScopeArtifactService

logger = structlog.get_logger(__name__)

UPLOAD_MIME_TYPES: dict[str, str] = {
    "txt": "text/plain",
    "md": "text/markdown",
    "pdf": "application/pdf",
}


def create_artifact_service(
    backend: str | None = None,
    bucket: str | None = None,
) -> BaseArtifactService:
    """Create the artifact service for *backend* (``memory`` or ``gcs``); defaults from config."""
    backend = (backend or config.ARTIFACT_SERVICE).strip().lower()
    if backend == "memory":
        return InMemoryArtifactService()
    if backend == "gcs":
        bucket = bucket or config.ARTIFACT_BUCKET
        if not bucket:
            raise ValueError("ARTIFACT_SERVICE=gcs requires ARTIFACT_BUCKET.")
        # The storage client uses Application Default Credentials; no credentials in code.
        return GcsArtifactService(bucket_name=bucket, project=config.GOOGLE_CLOUD_PROJECT)
    raise ValueError(f"Unknown ARTIFACT_SERVICE {backend!r}; use 'memory' or 'gcs'.")


class ArtifactServiceHandler:
    """Holds the artifact service shared by all runners, the upload path and the API.

    The ADK service (memory or GCS) is wrapped so that ``user:`` artifacts are shared by all
    agents (``SharedUserScopeArtifactService``).
    """

    def __init__(self, service: BaseArtifactService | None = None) -> None:
        inner = service or create_artifact_service()
        self._service = SharedUserScopeArtifactService(inner)
        self.backend = "gcs" if isinstance(inner, GcsArtifactService) else "memory"
        self.bucket = getattr(inner, "bucket_name", None)
        logger.info("Artifact service initialized", backend=self.backend, bucket=self.bucket)

    @property
    def service(self) -> BaseArtifactService:
        """The artifact service passed to every ``Runner`` (wrapped ADK service)."""
        return self._service

    async def save_upload(
        self,
        *,
        app_name: str,
        user_id: str,
        session_id: str,
        name: str,
        data: bytes,
    ) -> tuple[str, int]:
        """Store an uploaded file as a session artifact; returns ``(filename, version)``."""
        filename = sanitize_filename(name)
        extension = filename.rpartition(".")[2]
        mime_type = UPLOAD_MIME_TYPES.get(extension, "application/octet-stream")
        version = await self._service.save_artifact(
            app_name=app_name,
            user_id=user_id,
            session_id=session_id,
            filename=filename,
            artifact=types.Part.from_bytes(data=data, mime_type=mime_type),
            custom_metadata={"source": "upload"},
        )
        logger.info("Upload saved as artifact", backend=self.backend, app_name=app_name,
                    session_id=session_id, filename=filename, version=version, size_bytes=len(data))
        return filename, version


# ---------------------------------------------------------------------------
# Singleton – shared across all connections for the application lifetime.
# ---------------------------------------------------------------------------

artifact_service_handler = ArtifactServiceHandler()
