"""Compare the Summarizer's three web tools on the same questions (README "Web tools compared").

    python scripts/compare_web_tools.py

Runs load_web_page (plain function, no model), url_context_agent and google_search_agent
(each one model request with its built-in tool) from app/agent_repo/summaryzer_agent/agent.py.
Prints duration, size or token counts, the sources the tool reports and the answer.
Costs: four model requests with url_context, three with Google Search grounding.
"""

import asyncio
import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from google.adk.agents import LlmAgent  # noqa: E402
from google.adk.runners import Runner  # noqa: E402
from google.adk.sessions import InMemorySessionService  # noqa: E402
from google.adk.tools.load_web_page import load_web_page  # noqa: E402
from google.genai import types  # noqa: E402

from app.agent_repo.summaryzer_agent.agent import google_search_agent, url_context_agent  # noqa: E402

QUESTION = "Fasse in 2 Sätzen zusammen, was diese API liefert und ob ein API-Key nötig ist: {target}"
CASES = {
    "1 page exists": "https://open-meteo.com/en/docs/geocoding-api",
    "2 page missing": "https://open-meteo.com/does-not-exist-xyz",
    "3 topic, no URL": "die Open-Meteo Geocoding API",
}


async def ask(agent: LlmAgent, text: str) -> dict:
    """One question to one agent in a fresh session; answer, tokens and reported sources."""
    runner = Runner(app_name="web_tools", agent=agent, session_service=InMemorySessionService())
    session = await runner.session_service.create_session(app_name="web_tools", user_id="compare")
    start = time.perf_counter()
    answer, usage, sources, queries = "", None, [], []
    message = types.Content(role="user", parts=[types.Part(text=text)])
    async for event in runner.run_async(user_id="compare", session_id=session.id, new_message=message):
        if event.content and event.content.parts:
            answer = "".join(p.text or "" for p in event.content.parts if not p.thought) or answer
        usage = event.usage_metadata or usage
        grounding = event.grounding_metadata
        if grounding:
            queries = grounding.web_search_queries or queries
            # uri is a vertexaisearch redirect; the title is the source domain.
            sources += [c.web.title or c.web.uri for c in grounding.grounding_chunks or [] if c.web]
        url_meta = getattr(event, "url_context_metadata", None)
        if url_meta:
            sources += [f"{m.retrieved_url} ({m.url_retrieval_status})" for m in url_meta.url_metadata or []]
    return {
        "seconds": time.perf_counter() - start,
        "prompt_tokens": getattr(usage, "prompt_token_count", None),
        "tool_tokens": getattr(usage, "tool_use_prompt_token_count", None),
        "answer": " ".join(answer.split()),
        "sources": sources,
        "queries": queries,
    }


def report(tool: str, case: str, result: dict) -> None:
    print(f"\n## {case} | {tool}")
    for key, value in result.items():
        if value not in (None, [], ""):
            print(f"  {key}: {round(value, 1) if isinstance(value, float) else value}")


async def main() -> None:
    for case, target in CASES.items():
        if target.startswith("http"):
            start = time.perf_counter()
            text = load_web_page(target)
            report("load_web_page", case, {"seconds": time.perf_counter() - start, "chars": len(text),
                                           "answer": " ".join(text.split())[:200]})
            report("url_context_agent", case, await ask(url_context_agent, QUESTION.format(target=target)))
        else:
            print(f"\n## {case} | load_web_page, url_context_agent: not applicable (no URL)")
        report("google_search_agent", case, await ask(google_search_agent, QUESTION.format(target=target)))


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    asyncio.run(main())
