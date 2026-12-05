"""State and memory tools of the summarizer.

* State (Hands-on "Investigate state and session"): writes to ``tool_context.state`` become the
  ``state_delta`` of the tool-response event.
* Memory (Hands-on "Add memory bank"): saving to the Vertex AI Memory Bank happens only when
  the user asks for it, because a session can contain whole documents.
"""

from datetime import datetime, timezone

import structlog
from google.adk.agents.callback_context import CallbackContext
from google.adk.memory.memory_entry import MemoryEntry
from google.adk.tools.tool_context import ToolContext
from google.genai import types

logger = structlog.get_logger(__name__)

SUMMARY_LENGTHS = ("short", "medium", "long")


def save_summary_preference(length: str, tool_context: ToolContext) -> dict:
    """Save the user's preferred summary length for all future sessions.

    Args:
        length: "short", "medium" or "long".
    """
    value = length.strip().lower()
    if value not in SUMMARY_LENGTHS:
        return {"status": "error", "message": f"length must be one of {', '.join(SUMMARY_LENGTHS)}"}
    tool_context.state["user:summary_length"] = value  # user: survives "New Session"
    return {"status": "ok", "summary_length": value}


def get_last_summary(tool_context: ToolContext) -> dict:
    """Return the last answer of this session (stored via output_key="last_summary")."""
    last = tool_context.state.get("last_summary")
    if not last:
        return {"status": "not_found", "message": "No summary in this session yet."}
    return {"status": "ok", "last_summary": last}


def count_summary(tool_context: ToolContext) -> dict:
    """Count one more summary in this session. Call it once for every summary you write."""
    count = int(tool_context.state.get("summary_count", 0)) + 1
    tool_context.state["summary_count"] = count  # no prefix: this session only
    tool_context.state["temp:summary_counted"] = True  # temp: this invocation only, never stored
    return {"status": "ok", "summary_count": count}


async def memorize_session(tool_context: ToolContext) -> dict:
    """Save this conversation to long-term memory. Use only when the user asks you to remember it.

    The Memory Bank extracts facts about the user from the session's events (LLM-generated
    memories) and merges them with existing ones; this runs asynchronously in the cloud.
    """
    try:
        await tool_context.add_session_to_memory()
    except Exception as error:  # no memory service, permissions, quota …
        logger.warning("Saving session to memory failed", error_type=type(error).__name__)
        return {"status": "error", "message": "The conversation could not be saved to memory."}
    logger.info("Session sent to memory bank", session_id=tool_context.session.id)
    return {"status": "ok", "message": "Saved. New memories appear after a short delay."}


async def remember_fact(fact: str, tool_context: ToolContext) -> dict:
    """Store one fact about the user directly in long-term memory, without extraction.

    Args:
        fact: One short, self-contained statement, e.g. "Prefers summaries as 3 bullet points."
    """
    text = fact.strip()
    if not text:
        return {"status": "error", "message": "The fact is empty."}
    entry = MemoryEntry(
        content=types.Content(role="user", parts=[types.Part(text=text)]),
        author="user",
        timestamp=datetime.now(timezone.utc).isoformat(),
    )
    try:
        await tool_context.add_memory(memories=[entry])
    except Exception as error:
        logger.warning("Saving fact to memory failed", error_type=type(error).__name__)
        return {"status": "error", "message": "The fact could not be saved to memory."}
    logger.info("Fact stored in memory bank", session_id=tool_context.session.id)
    return {"status": "ok", "message": "Fact stored."}


async def autosave_session_to_memory(callback_context: CallbackContext) -> None:
    """after_agent_callback: save the session after every turn (variant B, see config switch).

    Returns None so the agent's answer stays unchanged. Errors never break the turn.
    """
    try:
        await callback_context.add_session_to_memory()
    except Exception as error:
        logger.warning("Auto-saving session to memory failed", error_type=type(error).__name__)
        return None
    logger.info("Session auto-saved to memory bank", session_id=callback_context.session.id)
    return None
