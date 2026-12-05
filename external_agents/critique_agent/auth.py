"""X-API-Key protection for the A2A server (server code, independent of the agent).

The Agent Card stays public (GET/HEAD on the well-known paths); every other request needs the
header ``X-API-Key`` with the value of the secret ``CRITIQUE_API_KEY``. Without a configured key
the server fails closed (503) instead of running unprotected.
"""

from __future__ import annotations

import logging
import secrets

from a2a.types import APIKeySecurityScheme, In, SecurityScheme
from a2a.utils.constants import AGENT_CARD_WELL_KNOWN_PATH, PREV_AGENT_CARD_WELL_KNOWN_PATH
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

logger = logging.getLogger("critique_agent.auth")

API_KEY_HEADER = "X-API-Key"
SCHEME_NAME = "apiKey"
PUBLIC_PATHS = frozenset({AGENT_CARD_WELL_KNOWN_PATH, PREV_AGENT_CARD_WELL_KNOWN_PATH})


def security_schemes() -> dict[str, SecurityScheme]:
    """Security scheme for the Agent Card (describes the protection; enforcement is the middleware)."""
    return {
        SCHEME_NAME: SecurityScheme(
            root=APIKeySecurityScheme(
                name=API_KEY_HEADER,
                in_=In.header,
                description="API key in the X-API-Key header; required for all calls except the Agent Card.",
            )
        )
    }


def security_requirement() -> list[dict[str, list[str]]]:
    """The card-level requirement that refers to the scheme above."""
    return [{SCHEME_NAME: []}]


class ApiKeyMiddleware:
    """Pure ASGI middleware: public Agent Card, everything else only with a valid X-API-Key."""

    def __init__(self, app: ASGIApp, api_key: str | None) -> None:
        self.app = app
        self.api_key = api_key or None
        if not self.api_key:
            logger.warning("CRITIQUE_API_KEY is not set: all calls except the Agent Card are refused (503)")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or self._is_public(scope):
            await self.app(scope, receive, send)
            return
        if not self.api_key:
            response = JSONResponse({"error": "Server not configured: API key missing"}, status_code=503)
        elif secrets.compare_digest(Headers(scope=scope).get(API_KEY_HEADER, "").encode(), self.api_key.encode()):
            await self.app(scope, receive, send)
            return
        else:
            logger.info("Rejected request without valid API key: %s %s", scope["method"], scope["path"])
            response = JSONResponse(
                {"error": f"Missing or invalid {API_KEY_HEADER} header"},
                status_code=401,
                headers={"WWW-Authenticate": API_KEY_HEADER},
            )
        await response(scope, receive, send)

    @staticmethod
    def _is_public(scope: Scope) -> bool:
        return scope["method"] in ("GET", "HEAD") and scope["path"] in PUBLIC_PATHS
