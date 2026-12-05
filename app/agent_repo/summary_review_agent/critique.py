"""Connection to the external critique agent (A2A) via ADK's ``RemoteA2aAgent``.

* ``RemoteA2aAgent`` (google.adk.a2a.agent, experimental in ADK 2.x) reads the Agent Card from
  ``<CRITIQUE_AGENT_URL>/.well-known/agent-card.json`` and sends JSON-RPC ``message/send``.
* The API key travels in the ``X-API-Key`` header of our own httpx client, handed over through
  an a2a ``ClientFactory`` (the ``httpx_client`` argument is deprecated in ADK).
* ``context_builder`` replaces the default "send the session history": the critique agent gets
  exactly one text message ``<ORIGINAL>…</ORIGINAL><SUMMARY>…</SUMMARY>`` built from the
  session state, so it judges each version independently.
* A failure (unreachable, timeout, 401, …) does not raise: ADK emits an event with
  ``error_message``; the judge node turns that into "not evaluated".
"""

from __future__ import annotations

import json
from typing import Any, Literal

import httpx
from a2a.client import ClientConfig, ClientFactory
from a2a.types import Part as A2APart
from a2a.types import TextPart
from google.adk.a2a.agent import RemoteA2aAgent
from pydantic import BaseModel, Field, ValidationError

from app import config

CRITIQUE_AGENT_NAME = "critique_agent"
API_KEY_HEADER = "X-API-Key"
CARD_PATH = "/.well-known/agent-card.json"

ORIGINAL_KEY = "review_original"
SUMMARY_KEY = "review_summary"


class CriteriaScores(BaseModel):
    faithfulness: int = Field(ge=1, le=10)
    coverage: int = Field(ge=1, le=10)
    conciseness: int = Field(ge=1, le=10)
    clarity: int = Field(ge=1, le=10)


class CritiqueResult(BaseModel):
    """The critique agent's answer (contract of external_agents/critique_agent/schema.py)."""

    overall_score: int = Field(ge=1, le=10)
    criteria: CriteriaScores
    issues: list[str] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)
    verdict: Literal["accept", "revise"]


def critique_request_text(original: str, summary: str) -> str:
    """The one message the critique agent expects."""
    return f"<ORIGINAL>\n{original}\n</ORIGINAL>\n<SUMMARY>\n{summary}\n</SUMMARY>"


def build_critique_message(ctx: Any, agent_name: str, part_converter: Any) -> tuple[list[A2APart], str | None]:
    """``context_builder`` for ``RemoteA2aAgent``: original and current summary from the session state."""
    state = ctx.session.state
    text = critique_request_text(state.get(ORIGINAL_KEY, ""), state.get(SUMMARY_KEY, ""))
    return [A2APart(root=TextPart(text=text))], None  # no context id: every evaluation is independent


def parse_critique(text: Any) -> CritiqueResult | None:
    """The validated evaluation, or None if the answer is not the agreed JSON."""
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        return CritiqueResult.model_validate(json.loads(text))
    except (json.JSONDecodeError, ValidationError):
        return None


def critique_http_client(api_key: str | None = None, timeout: float | None = None,
                         transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    """httpx client with the X-API-Key header and the request timeout (default 60 s)."""
    key = config.CRITIQUE_API_KEY if api_key is None else api_key
    headers = {API_KEY_HEADER: key} if key else {}
    seconds = config.CRITIQUE_TIMEOUT_SECONDS if timeout is None else timeout
    return httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(seconds), transport=transport)


def build_critique_agent(url: str | None = None, http_client: httpx.AsyncClient | None = None) -> RemoteA2aAgent:
    """The remote critique agent as an ADK agent (usable as a workflow node)."""
    base_url = (url or config.CRITIQUE_AGENT_URL).rstrip("/")
    client = http_client or critique_http_client()
    return RemoteA2aAgent(
        name=CRITIQUE_AGENT_NAME,
        agent_card=base_url + CARD_PATH,
        description="External critique agent (A2A): evaluates a summary against its original.",
        a2a_client_factory=ClientFactory(ClientConfig(httpx_client=client, streaming=False)),
        context_builder=build_critique_message,
        timeout=client.timeout.read or config.CRITIQUE_TIMEOUT_SECONDS,
    )
