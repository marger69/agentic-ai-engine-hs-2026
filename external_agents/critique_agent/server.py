"""A2A server of the critique agent: Agent Card + ``to_a2a`` (google.adk.a2a.utils.agent_to_a2a).

Start locally:  python server.py   (HOST/PORT from env, default 0.0.0.0:7860)
"""

from __future__ import annotations

import logging
import os

from a2a.types import AgentCapabilities, AgentCard, AgentSkill
from dotenv import load_dotenv
from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.adk.agents import BaseAgent
from starlette.applications import Starlette

from agent import build_agent
from auth import ApiKeyMiddleware, security_requirement, security_schemes

load_dotenv()  # local .env only; on Hugging Face the values come from secrets/variables

VERSION = "1.1.0"
DEFAULT_PUBLIC_URL = "http://localhost:7860"


def build_agent_card(public_url: str | None = None) -> AgentCard:
    """The public Agent Card; its RPC url comes from PUBLIC_URL."""
    url = (public_url or os.getenv("PUBLIC_URL") or DEFAULT_PUBLIC_URL).rstrip("/") + "/"
    skill = AgentSkill(
        id="evaluate_summary",
        name="Evaluate summary",
        description=(
            "Judges a summary against its original text on faithfulness, coverage, conciseness "
            "and clarity (1-10 each). Returns JSON: overall_score, criteria, issues, suggestions "
            "and verdict (accept if overall_score >= 7 and faithfulness >= 8, otherwise revise)."
        ),
        tags=["summary", "evaluation", "llm-as-a-judge", "critique"],
        examples=[
            "<ORIGINAL>Bern had 40 mm of rain on Monday; the Aare rose by 30 cm.</ORIGINAL>"
            "<SUMMARY>Heavy rain in Bern raised the Aare.</SUMMARY>",
            "<ORIGINAL>...full article text...</ORIGINAL><SUMMARY>...summary to check...</SUMMARY>",
        ],
        input_modes=["text/plain"],
        output_modes=["application/json"],
    )
    return AgentCard(
        name="critique_agent",
        description=(
            "Independent critique agent (LLM-as-a-Judge) that evaluates summaries. "
            "Send the original inside <ORIGINAL>...</ORIGINAL> and the summary inside "
            "<SUMMARY>...</SUMMARY> in one text message."
        ),
        url=url,
        version=VERSION,
        capabilities=AgentCapabilities(streaming=False),
        default_input_modes=["text/plain"],
        default_output_modes=["application/json"],
        skills=[skill],
        security_schemes=security_schemes(),
        security=security_requirement(),
    )


def create_app(
    agent: BaseAgent | None = None, public_url: str | None = None, api_key: str | None = None
) -> Starlette:
    """ASGI app: public Agent Card, JSON-RPC route protected by X-API-Key (CRITIQUE_API_KEY)."""
    app = to_a2a(agent or build_agent(), agent_card=build_agent_card(public_url))
    app.add_middleware(ApiKeyMiddleware, api_key=api_key or os.getenv("CRITIQUE_API_KEY"))
    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    uvicorn.run(app, host=os.getenv("HOST", "0.0.0.0"), port=int(os.getenv("PORT", "7860")))
