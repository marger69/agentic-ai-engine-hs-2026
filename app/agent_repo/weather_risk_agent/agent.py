"""Weather Risk Management Agent: chat front end of the weather risk workflow."""

from google.adk.agents import LlmAgent

from app import config
from app.agent_repo.weather_risk_agent.prompt import WEATHER_RISK_AGENT_INSTRUCTION
from app.agent_repo.weather_risk_agent.tools import analyze_weather_risk

weather_risk_agent = LlmAgent(
    # The name doubles as the agent ID used by the registry and handlers.
    name="weather_risk_agent",
    model=config.DEFAULT_LLM_MODEL,
    description="Analyses weather risks with possible insurance relevance for Swiss places.",
    instruction=WEATHER_RISK_AGENT_INSTRUCTION,
    tools=[analyze_weather_risk],
)
