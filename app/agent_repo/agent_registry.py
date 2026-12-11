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

Optional server-side fields:
  documents      True: the chat accepts one TXT/MD/PDF upload. The model gets the extracted
                 text; the original file is stored as session artifact (ARTIFACT_SERVICE:
                 memory or GCS). The session is private and in memory (no Memory Bank unless
                 has_memory, no artifact plugin) and its state is not written to the log.
  stream_authors only events of these authors reach the chat (a workflow hides the events of
                 its inner agents, e.g. intermediate summaries and the critique JSON).
"""

from google.adk.agents import BaseAgent
from google.adk.workflow import Workflow

from app.agent_repo.greeting_agent import greeting_agent
from app.agent_repo.summary_review_agent import summary_review_agent
from app.agent_repo.summary_review_agent.workflow import WORKFLOW_NAME as SUMMARY_REVIEW_WORKFLOW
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
        "documents": True,
        "has_artifacts": True,  # uploads and saved documents in the Artifacts tab
        "has_memory": True,  # Memory Bank: saves only on request ("Merk dir das")
        "has_knowledge": True,  # OKF knowledge base (knowledge/) in the Knowledge tab
        "has_rag": True,  # RAG Engine document archive (rag_search, only with RAG_ENABLED=true)
    },
    "summary_review_agent": {
        "agent": summary_review_agent,
        "label": "Summarizer + Critique",
        "name": "Summarizer + Critique (A2A)",
        "description": (
            "Fasst Text oder ein Dokument zusammen, lässt die Zusammenfassung von einem externen "
            "Critique-Agenten (A2A) bewerten und überarbeitet sie bis zu zweimal."
        ),
        "icon": "🧐",
        "documents": True,
        "has_artifacts": True,
        "has_knowledge": True,
        "stream_authors": [SUMMARY_REVIEW_WORKFLOW],
        "greeting": (
            "Füge einen Text ein oder lade eine TXT-, MD- oder PDF-Datei hoch. "
            "Schreibe zur Datei „als PDF speichern“ (oder danach „Speichere das als PDF“), "
            "um die Zusammenfassung mit Bewertung zu speichern."
        ),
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


def get_agent(agent_id: str) -> BaseAgent | Workflow:
    """Look up an agent (or workflow) by ID. Raises KeyError if not found."""
    entry = AGENT_REGISTRY[agent_id]
    return entry["agent"]


def handles_documents(agent_id: str | None) -> bool:
    """True for agents with document upload and a private in-memory session."""
    return bool(AGENT_REGISTRY.get(agent_id or "", {}).get("documents"))


def uses_memory(agent_id: str | None) -> bool:
    """True if the agent's runner gets the Memory Bank service.

    Document agents are excluded unless they opt in with ``has_memory``.
    """
    meta = AGENT_REGISTRY.get(agent_id or "", {})
    return bool(meta.get("has_memory")) or not meta.get("documents")


def stream_authors(agent_id: str | None) -> set[str] | None:
    """Authors whose events reach the chat; None means all."""
    authors = AGENT_REGISTRY.get(agent_id or "", {}).get("stream_authors")
    return set(authors) if authors else None


def list_agents() -> list[dict]:
    """Return metadata for all registered agents (for the UI).

    The UI also understands the optional flags ``has_artifacts``,
    ``has_memory``, ``has_rag`` and ``has_knowledge``; when set to True it shows the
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
            "accepts_files": bool(meta.get("documents")),
            "has_artifacts": bool(meta.get("has_artifacts")),
            "has_memory": bool(meta.get("has_memory")),
            "has_rag": bool(meta.get("has_rag")),
            "has_knowledge": bool(meta.get("has_knowledge")),
        }
        for agent_id, meta in AGENT_REGISTRY.items()
    ]
