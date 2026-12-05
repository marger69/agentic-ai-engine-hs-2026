"""State tools of the summarizer (Hands-on "Investigate state and session").

Writes to ``tool_context.state`` become the ``state_delta`` of the tool-response event.
"""

from google.adk.tools.tool_context import ToolContext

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
