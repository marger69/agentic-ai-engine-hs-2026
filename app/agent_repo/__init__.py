"""Agent repository – central registry of all available agents."""

from .agent_registry import AGENT_REGISTRY, get_agent, handles_documents, list_agents, stream_authors, uses_memory
from .greeting_agent import greeting_agent

__all__ = [
	"greeting_agent",
	"AGENT_REGISTRY",
	"get_agent",
	"handles_documents",
	"stream_authors",
	"uses_memory",
	"list_agents",
]
