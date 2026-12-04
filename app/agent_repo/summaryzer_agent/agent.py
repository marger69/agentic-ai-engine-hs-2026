"""Agent for concise summaries of user-provided text and documents."""

from google.adk.agents import LlmAgent
from google.adk.tools import google_search, url_context
from google.adk.tools.load_web_page import load_web_page

from app import config
from app.agent_repo.summaryzer_agent.prompt import SUMMARYZER_INSTRUCTION

summaryzer_agent = LlmAgent(
    # The name doubles as the agent ID used by the registry and handlers.
    name="summaryzer_agent",
    model=config.DEFAULT_LLM_MODEL,
    description="Summarizes text and uploaded documents.",
    instruction=SUMMARYZER_INSTRUCTION,
    tools=[
        google_search,  # built-in Gemini grounding via Google Search
        url_context,  # built-in Gemini retrieval of URLs given by the user
        load_web_page,  # function tool: fallback fetch of raw page text
    ],
)
