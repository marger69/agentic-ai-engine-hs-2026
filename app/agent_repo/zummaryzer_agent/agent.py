"""Agent for concise summaries of user-provided text and documents."""

from google.adk.agents import LlmAgent

from app import config
from app.agent_repo.zummaryzer_agent.prompt import ZUMMARYZER_INSTRUCTION

zummaryzer_agent = LlmAgent(
    name="zummaryzer_agent",
    model=config.DEFAULT_LLM_MODEL,
    description="Summarizes text and uploaded documents.",
    instruction=ZUMMARYZER_INSTRUCTION,
)
