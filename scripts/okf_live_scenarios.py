"""Run the OKF UI scenarios 2 and 3 against the real model and print the tool-call order.

    python scripts/okf_live_scenarios.py [RUNS]

Uses the real summaryzer_agent and the model from .env (costs a few model calls per run).
Memory and artifacts stay in memory: nothing is written to the Memory Bank or the bucket.
Expected order and pass criteria: docs/okf_ui_scenarios.md.
"""

import asyncio
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from google.adk.artifacts import InMemoryArtifactService  # noqa: E402
from google.adk.memory import InMemoryMemoryService  # noqa: E402
from google.adk.runners import Runner  # noqa: E402
from google.adk.sessions import InMemorySessionService  # noqa: E402
from google.genai import types  # noqa: E402

from app.agent_repo.summaryzer_agent.agent import summaryzer_agent  # noqa: E402

PROTOCOL = (ROOT / "docs" / "okf_scenarios" / "protokoll-beispiel.txt").read_text(encoding="utf-8")
SCENARIOS = {
    "2-protokoll": PROTOCOL + "\n\nBitte zusammenfassen.",
    "3-frage": "Was ist der Unterschied zwischen extraktiver und abstraktiver Zusammenfassung?",
}
SHOWN_ARGS = ("query", "doc_type", "doc_id", "link_type")


async def run_scenario(name: str, text: str, runs: int) -> None:
    """Each run in a fresh session; prints the tool calls in order and the last answer lines."""
    runner = Runner(
        app_name="okf_live",
        agent=summaryzer_agent,
        session_service=InMemorySessionService(),
        memory_service=InMemoryMemoryService(),
        artifact_service=InMemoryArtifactService(),
    )
    for number in range(1, runs + 1):
        session = await runner.session_service.create_session(app_name="okf_live", user_id="okf-test")
        calls: list[str] = []
        answer = ""
        message = types.Content(role="user", parts=[types.Part(text=text)])
        async for event in runner.run_async(user_id="okf-test", session_id=session.id, new_message=message):
            for call in event.get_function_calls():
                args = {k: v for k, v in (call.args or {}).items() if k in SHOWN_ARGS}
                calls.append(f"{call.name} {args}" if args else call.name)
            if event.author == summaryzer_agent.name and event.content and not event.get_function_calls():
                text_out = "".join(p.text or "" for p in event.content.parts or [] if not p.thought)
                answer = text_out or answer
        print(f"\n=== {name}, run {number}: {len(calls)} tool calls")
        for index, call in enumerate(calls, 1):
            print(f"  {index}. {call}")
        print("  answer ends with:", answer.strip().splitlines()[-1] if answer.strip() else "<no answer>")


async def main() -> None:
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    for name, text in SCENARIOS.items():
        await run_scenario(name, text, runs)


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    asyncio.run(main())
