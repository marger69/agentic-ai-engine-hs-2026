"""Artifact service wrapper: user-scoped artifacts (``user:``) shared by all agents of the app.

ADK scopes every artifact by ``app_name`` – also the ``user:`` ones – and our runners use one
app per agent (``<agent>_app``). A summary that "Summarizer + Critique" saved for later would
therefore be invisible to the Summarizer. This wrapper stores all ``user:`` artifacts under one
shared app name; session artifacts stay in the agent's own app:

    {agent}_app/{user}/{session}/{filename}/{version}     session scope (unchanged)
    user_documents/{user}/user/user:{filename}/{version}  user scope, all agents

All other behaviour (versions, MIME types, metadata) is the wrapped service's.
"""

from typing import Any

from google.adk.artifacts import BaseArtifactService
from google.adk.artifacts.base_artifact_service import ArtifactVersion
from google.genai import types

from app.context.artifacts.filenames import USER_PREFIX

SHARED_USER_APP_NAME = "user_documents"


class SharedUserScopeArtifactService(BaseArtifactService):
    """Delegates to *inner*; ``user:`` artifacts of all apps use the app name *shared_app_name*."""

    def __init__(self, inner: BaseArtifactService, shared_app_name: str = SHARED_USER_APP_NAME) -> None:
        self.inner = inner
        self.shared_app_name = shared_app_name

    def _app(self, app_name: str, filename: str) -> str:
        return self.shared_app_name if filename.startswith(USER_PREFIX) else app_name

    async def save_artifact(
        self,
        *,
        app_name: str,
        user_id: str,
        filename: str,
        artifact: types.Part | dict[str, Any],
        session_id: str | None = None,
        custom_metadata: dict[str, Any] | None = None,
    ) -> int:
        return await self.inner.save_artifact(
            app_name=self._app(app_name, filename), user_id=user_id, filename=filename,
            artifact=artifact, session_id=session_id, custom_metadata=custom_metadata,
        )

    async def load_artifact(
        self,
        *,
        app_name: str,
        user_id: str,
        filename: str,
        session_id: str | None = None,
        version: int | None = None,
    ) -> types.Part | None:
        return await self.inner.load_artifact(
            app_name=self._app(app_name, filename), user_id=user_id, filename=filename,
            session_id=session_id, version=version,
        )

    async def list_artifact_keys(
        self, *, app_name: str, user_id: str, session_id: str | None = None
    ) -> list[str]:
        """Session artifacts of *app_name* plus the shared ``user:`` artifacts."""
        own = (
            await self.inner.list_artifact_keys(app_name=app_name, user_id=user_id, session_id=session_id)
            if session_id else []
        )
        shared = await self.inner.list_artifact_keys(app_name=self.shared_app_name, user_id=user_id)
        return sorted(
            {key for key in own if not key.startswith(USER_PREFIX)}
            | {key for key in shared if key.startswith(USER_PREFIX)}
        )

    async def delete_artifact(
        self, *, app_name: str, user_id: str, filename: str, session_id: str | None = None
    ) -> None:
        await self.inner.delete_artifact(
            app_name=self._app(app_name, filename), user_id=user_id, filename=filename, session_id=session_id,
        )

    async def list_versions(
        self, *, app_name: str, user_id: str, filename: str, session_id: str | None = None
    ) -> list[int]:
        return await self.inner.list_versions(
            app_name=self._app(app_name, filename), user_id=user_id, filename=filename, session_id=session_id,
        )

    async def list_artifact_versions(
        self, *, app_name: str, user_id: str, filename: str, session_id: str | None = None
    ) -> list[ArtifactVersion]:
        return await self.inner.list_artifact_versions(
            app_name=self._app(app_name, filename), user_id=user_id, filename=filename, session_id=session_id,
        )

    async def get_artifact_version(
        self,
        *,
        app_name: str,
        user_id: str,
        filename: str,
        session_id: str | None = None,
        version: int | None = None,
    ) -> ArtifactVersion | None:
        return await self.inner.get_artifact_version(
            app_name=self._app(app_name, filename), user_id=user_id, filename=filename,
            session_id=session_id, version=version,
        )
