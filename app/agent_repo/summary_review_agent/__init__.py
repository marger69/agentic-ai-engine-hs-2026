"""Summarizer + external critique agent (A2A) as an ADK Workflow."""

from .workflow import build_review_workflow

# One graph for the chat (the httpx client opens connections lazily, on the first request).
summary_review_agent = build_review_workflow()

__all__ = ["build_review_workflow", "summary_review_agent"]
