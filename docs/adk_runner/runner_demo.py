"""Minimal ADK Runner demo (google-adk 2.15.0).

One LlmAgent with one function tool, one Runner with InMemorySessionService,
two messages in the same session. Every event is printed with author, type,
function calls/responses and state_delta. A tiny plugin logs when the runner
calls the plugin hooks, so their order is visible next to the events.

Run from the repository root:
    .venv/Scripts/python.exe docs/adk_runner/runner_demo.py

Model access: uses the project's .env (Vertex AI via ADC, DEFAULT_LLM_MODEL).
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

from google.adk.agents import LlmAgent  # noqa: E402
from google.adk.apps import App  # noqa: E402
from google.adk.plugins import BasePlugin  # noqa: E402
from google.adk.runners import Runner  # noqa: E402
from google.adk.sessions import InMemorySessionService  # noqa: E402
from google.adk.tools import ToolContext  # noqa: E402
from google.genai import types  # noqa: E402

APP_NAME = "runner_demo"
USER_ID = "demo_user"
SESSION_ID = "demo_session"
MODEL = os.getenv("DEFAULT_LLM_MODEL", "gemini-3.5-flash")


def add_to_shopping_list(item: str, tool_context: ToolContext) -> dict[str, Any]:
    """Adds an item to the user's shopping list.

    Args:
      item: The item to add, e.g. "milk".

    Returns:
      The current shopping list.
    """
    items = list(tool_context.state.get("shopping_list", []))
    items.append(item)
    # Writing to tool_context.state does not touch the session directly: the
    # write lands in tool_context.actions.state_delta and is committed when the
    # runner appends the function-response event (session_service.append_event).
    tool_context.state["shopping_list"] = items
    tool_context.state["user:last_item"] = item  # user-scoped prefix
    tool_context.state["temp:scratch"] = "not persisted"  # trimmed on append
    return {"status": "ok", "shopping_list": items}


class HookTracePlugin(BasePlugin):
    """Prints when the runner invokes each plugin hook."""

    def __init__(self) -> None:
        super().__init__(name="hook_trace")

    async def on_user_message_callback(self, *, invocation_context, user_message):
        print(f"  [plugin] on_user_message  invocation={invocation_context.invocation_id}")

    async def before_run_callback(self, *, invocation_context):
        print("  [plugin] before_run")

    async def before_agent_callback(self, *, agent, callback_context):
        print(f"  [plugin] before_agent     agent={agent.name}")

    async def before_model_callback(self, *, callback_context, llm_request):
        print(f"  [plugin] before_model     contents={len(llm_request.contents)}")

    async def before_tool_callback(self, *, tool, tool_args, tool_context):
        print(f"  [plugin] before_tool      {tool.name}({tool_args})")

    async def on_event_callback(self, *, invocation_context, event):
        print(f"  [plugin] on_event         id={event.id[:8]} author={event.author}")

    async def after_run_callback(self, *, invocation_context):
        print("  [plugin] after_run")


def describe(event) -> None:
    kinds = []
    if event.partial:
        kinds.append("partial")
    calls = event.get_function_calls()
    responses = event.get_function_responses()
    if calls:
        kinds.append("function_call")
    if responses:
        kinds.append("function_response")
    text = "".join(p.text or "" for p in (event.content.parts or [])) if event.content else ""
    if text:
        kinds.append("text")
    if event.is_final_response():
        kinds.append("FINAL")
    print(f"EVENT author={event.author!r} type={'+'.join(kinds) or 'control'} "
          f"invocation={event.invocation_id} id={event.id[:8]}")
    for fc in calls:
        print(f"    call     {fc.name}({fc.args}) id={fc.id}")
    for fr in responses:
        print(f"    response {fr.name} -> {fr.response}")
    if text:
        print(f"    text     {text.strip()[:200]}")
    if event.actions and event.actions.state_delta:
        print(f"    state_delta {event.actions.state_delta}")


async def main() -> None:
    agent = LlmAgent(
        name="shopping_agent",
        model=MODEL,
        instruction=(
            "You manage a shopping list. Use add_to_shopping_list for every item "
            "the user wants to add. Answer briefly in German."
        ),
        tools=[add_to_shopping_list],
        output_key="last_answer",  # final text also lands in state_delta
    )
    app = App(name=APP_NAME, root_agent=agent, plugins=[HookTracePlugin()])
    session_service = InMemorySessionService()
    await session_service.create_session(
        app_name=APP_NAME, user_id=USER_ID, session_id=SESSION_ID
    )

    async with Runner(app=app, session_service=session_service) as runner:
        for text in ["Setz bitte Milch auf meine Einkaufsliste.",
                     "Und noch Brot. Was steht jetzt drauf?"]:
            print(f"\n=== USER: {text}")
            async for event in runner.run_async(
                user_id=USER_ID,
                session_id=SESSION_ID,
                new_message=types.UserContent(parts=[types.Part(text=text)]),
                yield_user_message=True,
            ):
                describe(event)

    session = await session_service.get_session(
        app_name=APP_NAME, user_id=USER_ID, session_id=SESSION_ID
    )
    print("\n=== Stored session")
    print(f"events: {len(session.events)}")
    print(f"state:  {session.state}")


if __name__ == "__main__":
    asyncio.run(main())
