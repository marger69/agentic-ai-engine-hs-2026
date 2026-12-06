"""Handler for agent team management and orchestration."""

from collections.abc import AsyncGenerator

import structlog

from google.adk.apps.app import App
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai.types import Content, Part

from app import config
from app.agent_repo import get_agent, handles_documents, stream_authors, uses_memory
from app.handlers.agent_team_app import create_agent_app
from app.handlers.session_handler import SessionHandler
from app.context.artifacts.artifact_service_handler import artifact_service_handler
from app.context.memory.memory_bank_handler import memory_bank_handler

logger = structlog.get_logger(__name__)


class AgentTeamHandler:

    def __init__(self, session_handler: SessionHandler) -> None:
        self._session_handler = session_handler
        self._private_session_handler = SessionHandler(InMemorySessionService())
        self.session_id: str | None = None
        self.runner: Runner | None = None
        self.agent_id: str | None = None

    async def create_agent_team_runner(self, agent_id: str) -> str:
        """Set up a runner for *agent_id*, reusing any existing session."""
        try:
            agent = get_agent(agent_id)
            documents = handles_documents(agent_id)
            agent_app = create_agent_app(agent, documents=documents)
            session_handler = self._private_session_handler if documents else self._session_handler

            session = await session_handler.get_or_create_session(
                app_name=agent_app.name,
                agent_id=agent_id,
            )

            self.session_id = session.id
            self.agent_id = agent_id
            self.runner = self._build_runner(agent_app, session_handler, agent_id)

            logger.info(
                "Created agent runner",
                agent_id=agent_id,
                session_id=self.session_id,
            )

        except KeyError:
            logger.error("Unknown agent requested", agent_id=agent_id)
            raise ValueError(f"Unknown agent: {agent_id}")
        except Exception as e:
            logger.error(
                "Failed to create agent runner",
                agent_id=agent_id,
                error=str(e),
            )
            raise

        return self.session_id

    async def switch_agent(self, agent_id: str) -> str:
        """Switch to a different agent, resuming its existing session."""
        logger.info("Switching agent", from_agent=self.agent_id, to_agent=agent_id)
        return await self.create_agent_team_runner(agent_id)

    async def create_new_session(self) -> str:
        """Reset the session for the current agent and return the new session_id."""
        if not self.agent_id:
            raise ValueError("No agent is currently active.")
        agent = get_agent(self.agent_id)
        documents = handles_documents(self.agent_id)
        agent_app = create_agent_app(agent, documents=documents)
        session_handler = self._private_session_handler if documents else self._session_handler
        if documents and self.session_id:
            await session_handler.service.delete_session(
                app_name=agent_app.name,
                user_id=config.USER_ID,
                session_id=self.session_id,
            )
        session = await session_handler.reset_session(
            app_name=agent_app.name,
            agent_id=self.agent_id,
        )
        self.session_id = session.id
        self.runner = self._build_runner(agent_app, session_handler, self.agent_id)
        logger.info("Created new session", agent_id=self.agent_id, session_id=self.session_id)
        return self.session_id

    @staticmethod
    def _build_runner(agent_app: App, session_handler: SessionHandler, agent_id: str) -> Runner:
        """Runner with the shared artifact service (memory or GCS) and, if used, the Memory Bank."""
        runner_kwargs = dict(
            app=agent_app,
            session_service=session_handler.service,
            artifact_service=artifact_service_handler.service,
        )
        if uses_memory(agent_id) and memory_bank_handler.service is not None:
            runner_kwargs["memory_service"] = memory_bank_handler.service
        return Runner(**runner_kwargs)

    async def save_upload(self, upload: dict) -> tuple[str, int] | None:
        """Store an uploaded file as artifact of the current session.

        Returns ``(filename, version)``, or None if storing failed: the upload is still
        summarized, the failure is only logged.
        """
        if not self.runner or not self.session_id:
            raise RuntimeError("Agent team runner has not been created yet.")
        try:
            return await artifact_service_handler.save_upload(
                app_name=self.runner.app_name,
                user_id=config.USER_ID,
                session_id=self.session_id,
                name=upload["name"],
                data=upload["data"],
            )
        except Exception:
            logger.warning("Failed to save upload as artifact", agent_id=self.agent_id, exc_info=True)
            return None

    @staticmethod
    def _build_user_content(
        text: str,
        files: list[dict] | None = None,
    ) -> Content:
        """Build a ``Content`` message from text and optional file attachments.

        Each file dict is expected to have:
          - ``name`` (str): filename
          - ``mime`` (str): MIME type
          - ``data`` (bytes): raw file bytes

        Text-decodable files (text/*, application/json, …) are inlined as
        text parts so the model can reason over them directly. Binary files
        are sent as ``inline_data`` parts.
        """
        parts: list[Part] = []

        _TEXT_MIME_PREFIXES = ("text/", "application/json", "application/xml",
                              "application/javascript", "application/x-yaml")

        if files:
            for f in files:
                mime: str = f.get("mime", "application/octet-stream")
                data: bytes = f["data"]
                name: str = f.get("name", "file")

                if any(mime.startswith(p) for p in _TEXT_MIME_PREFIXES):
                    # Decode to string so the LLM can read it directly
                    try:
                        decoded = data.decode("utf-8")
                    except UnicodeDecodeError:
                        decoded = data.decode("latin-1")
                    parts.append(Part(text=f"[File: {name}]\n{decoded}"))
                else:
                    parts.append(Part(inline_data={"mime_type": mime, "data": data}))

        if text:
            parts.append(Part(text=text))

        if not parts:
            parts.append(Part(text=""))

        return Content(parts=parts, role="user")

    async def _log_session(self) -> None:
        """Fetch the current session and log it in a structured way."""
        try:
            documents = handles_documents(self.agent_id)
            session_handler = self._private_session_handler if documents else self._session_handler
            session = await session_handler.service.get_session(
                app_name=f"{self.agent_id}_app",
                user_id=config.USER_ID,
                session_id=self.session_id,
            )
            if session is None:
                return
            # Names only (no arguments): which tools ran in the last turn. preload_memory never
            # appears here, it is no function call (see google/adk/tools/preload_memory_tool.py).
            last_invocation = session.events[-1].invocation_id if session.events else None
            tool_calls = [
                call.name
                for event in session.events
                if event.invocation_id == last_invocation
                for call in event.get_function_calls()
            ]
            logger.info(
                "Session state after turn",
                session_id=session.id,
                app_name=session.app_name,
                user_id=session.user_id,
                event_count=len(session.events),
                tool_calls=tool_calls,
                state_keys=list(session.state.keys()),
                # Document agents keep the user's text in the state: never log its content.
                state="<omitted>" if documents else session.state,
                last_update_time=session.last_update_time,
            )
        except Exception:
            logger.warning("Failed to log session state", exc_info=True)

    async def get_agent_response(self, user_query: str, *, files: list[dict] | None = None) -> str:
        """Send a user query and return the final agent response text."""
        if not self.runner or not self.session_id:
            raise RuntimeError("Agent team runner has not been created yet.")

        user_message = self._build_user_content(user_query, files)

        try:
            final_response_text = ""
            for event in self.runner.run(
                user_id=config.USER_ID,
                session_id=self.session_id,
                new_message=user_message,
            ):
                if event.is_final_response() and event.content and event.content.parts:
                    final_response_text = "".join(
                        part.text for part in event.content.parts if part.text
                    )

            logger.info(
                "Received response from agent team",
                response_length=len(final_response_text),
            )
            await self._log_session()
            return final_response_text

        except Exception as e:
            logger.error(
                "Failed to get response from agent team",
                error=str(e),
            )
            raise

    async def stream_agent_response(
        self,
        user_query: str,
        *,
        files: list[dict] | None = None,
    ) -> AsyncGenerator[dict, None]:
        """Stream events from the agent runner via run_async.

        Yields dicts with keys: ``type`` (event kind) and ``content`` (text).
        Only events that carry textual content are yielded to the caller.

        Args:
            user_query: The user's text message.
            files: Optional list of dicts with keys ``name``, ``mime``, ``data`` (bytes).
        """
        if not self.runner or not self.session_id:
            raise RuntimeError("Agent team runner has not been created yet.")

        user_message = self._build_user_content(user_query, files)
        visible_authors = stream_authors(self.agent_id)

        try:
            async for event in self.runner.run_async(
                user_id=config.USER_ID,
                session_id=self.session_id,
                new_message=user_message,
            ):
                if visible_authors is not None and event.author not in visible_authors:
                    continue  # e.g. intermediate summaries and the critique JSON of a workflow
                # Extract text from event content parts
                if event.content and event.content.parts:
                    text = "".join(
                        part.text for part in event.content.parts if part.text
                    )
                    if text:
                        yield {
                            "type": "final" if event.is_final_response() else "partial",
                            "author": event.author or "agent",
                            "content": text,
                        }

        except Exception as e:
            logger.error("Streaming error", error=str(e))
            yield {"type": "error", "author": "system", "content": str(e)}
            return

        await self._log_session()
    