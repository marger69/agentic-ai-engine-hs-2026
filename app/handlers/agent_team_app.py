"""App factory for agent management and orchestration."""

from google.adk.agents import BaseAgent
from google.adk.apps.app import App
from google.adk.plugins.save_files_as_artifacts_plugin import SaveFilesAsArtifactsPlugin
from google.adk.workflow import Workflow


def create_agent_app(agent: BaseAgent | Workflow, *, documents: bool = False) -> App:
    """Create an ADK App wrapping the given agent or workflow.

    Document agents get no artifact plugin: uploaded files are not stored.
    """
    return App(
        name=f"{agent.name}_app",
        root_agent=agent,
        plugins=[] if documents else [SaveFilesAsArtifactsPlugin()],
    )
