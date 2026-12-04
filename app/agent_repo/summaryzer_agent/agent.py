"""Agent for concise summaries of user-provided text and documents."""

from google.adk.agents import LlmAgent

from google.adk.tools import google_search, url_context
from google.adk.tools.load_web_page import load_web_page

from app import config
from app.agent_repo.summaryzer_agent.prompt import SUMMARYZER_INSTRUCTION

zummaryzer_agent = LlmAgent(
    name="zummaryzer_agent",
    model=config.DEFAULT_LLM_MODEL,
    description="Summarizes text and uploaded documents.",
    instruction=SUMMARYZER_INSTRUCTION,
    tools=[google_search, url_context, load_web_page],
)
