"""Agent registry – maps agent_id to LlmAgent instances and display metadata.

To add a new agent:
  1. Create a new sub-package under agent_repo/
  2. Import the agent here
  3. Add an entry to AGENT_REGISTRY

Optional display fields understood by the chat UI:
  name      full display name (default: "<label> Agent")
  chat_mode "workflow": the chat sends the user's input (a place) to the programmatic
            workflow (POST /api/v1/weather-risk/team/stream) and only shows its validated
            events; the input never reaches an LLM that could steer the workflow.
  greeting  fixed greeting shown when the agent is selected (instead of asking the LLM)
"""

from google.adk.agents import LlmAgent

from app.agent_repo.greeting_agent import greeting_agent
from app.agent_repo.summaryzer_agent import summaryzer_agent
from app.agent_repo.weather_risk_agent import weather_risk_agent


AGENT_REGISTRY: dict[str, dict] = {
    "greeting_agent": {
        "agent": greeting_agent,
        "label": "Welcome",
        "description": "Begrüsst Studierende und hilft beim Einstieg.",
        "icon": "👋",
    },
    "summaryzer_agent": {
        "agent": summaryzer_agent,
        "label": "Summarizer",
        "description": "Fasst Texte und Dokumente zusammen.",
        "icon": "📄",
    },
    "weather_risk_agent": {
        "agent": weather_risk_agent,
        "label": "Weather Risk Management",
        "name": "Weather Risk Management KI-Agent",
        "description": (
            "Analysiert Wetterrisiken für einen Ort und zeigt mögliche versicherungsrelevante "
            "Auswirkungen mit menschlicher Freigabe."
        ),
        "icon": "🌦️",
        "chat_mode": "workflow",
        "greeting": "Bitte gib einen Ort ein (z. B. Bern).",
    },
}


def get_agent(agent_id: str) -> LlmAgent:
    """Look up an agent by ID. Raises KeyError if not found."""
    entry = AGENT_REGISTRY[agent_id]
    return entry["agent"]


def list_agents() -> list[dict]:
    """Return metadata for all registered agents (for the UI).

    The UI also understands the optional flags ``has_artifacts``,
    ``has_memory`` and ``has_rag``; when set to True it shows the
    corresponding panel for that agent.
    """
    return [
        {
            "id": agent_id,
            "label": meta["label"],
            "description": meta["description"],
            "icon": meta["icon"],
            "name": meta.get("name", f"{meta['label']} Agent"),
            "chat_mode": meta.get("chat_mode", "llm"),
            "greeting": meta.get("greeting"),
        }
        for agent_id, meta in AGENT_REGISTRY.items()
    ]
