"""Tests of the Weather Risk Management Agent (chat front end of the weather risk workflow)."""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from app.agent_repo import AGENT_REGISTRY, get_agent, list_agents
from app.agent_repo.weather_risk_agent import tools
from app.agent_repo.weather_risk_agent.tools import analyze_weather_risk
from app.api.fastapi_app import create_app
from app.weather_risk import service, team
from app.weather_risk.settings import load_settings
from app.weather_risk.state import RequestInfo
from app.weather_risk.storage import SQLiteStore
from tests.test_weather_risk_team import FakeRunner


@pytest.fixture
def workflow_env(monkeypatch, tmp_path):
    """Local SQLite storage and fake workflow agents: no LLM and no weather API."""
    database = str(tmp_path / "chat.sqlite3")
    monkeypatch.setenv("WEATHER_RISK_SQLITE_PATH", database)
    for name in ("K_SERVICE", "WEATHER_RISK_STORE", "WEATHER_PROVIDER", "WEATHER_RISK_MAX_RETRIES"):
        monkeypatch.delenv(name, raising=False)
    runner = FakeRunner()

    async def fake_run_agent(name, payload):
        return await runner(name, payload)

    monkeypatch.setattr(team, "run_agent", fake_run_agent)
    return database, runner


def run_tool(**arguments):
    return asyncio.run(analyze_weather_risk(**arguments))


# ---- registration ----------------------------------------------------------------------


def test_agent_is_registered_with_its_tool():
    entry = AGENT_REGISTRY["weather_risk_agent"]
    assert entry["label"] == "Weather Risk Management" and entry["icon"]  # the UI appends " Agent"
    agent = get_agent("weather_risk_agent")
    assert agent.name == "weather_risk_agent"
    assert [tool.__name__ for tool in agent.tools] == ["analyze_weather_risk"]
    assert any(item["id"] == "weather_risk_agent" for item in list_agents())
    assert list(AGENT_REGISTRY)[:2] == ["greeting_agent", "summaryzer_agent"]  # existing agents unchanged


def test_agent_is_offered_and_selectable_in_the_chat():
    with TestClient(create_app()) as client:
        agents = client.get("/api/v1/agents").json()["agents"]
        assert {"greeting_agent", "summaryzer_agent", "weather_risk_agent"} <= {item["id"] for item in agents}
        with client.websocket_connect("/api/v1/ws/chat") as ws:
            assert ws.receive_json()["type"] == "agent_ready"
            ws.send_json({"action": "select_agent", "agent_id": "weather_risk_agent"})
            ready = ws.receive_json()
            assert ready["type"] == "agent_ready" and ready["agent_id"] == "weather_risk_agent"


# ---- the tool ----------------------------------------------------------------------------


def test_severe_simulated_analysis_is_compact_labelled_and_stored(workflow_env):
    database, runner = workflow_env
    result = run_tool(
        place="Bern", question="Wie ist das Risiko?", use_simulated_data=True, simulation_scenario="storm_severe"
    )
    assert result["status"] == "WAITING_FOR_HUMAN_APPROVAL" and result["human_approval_required"]
    assert result["data_origin"] == "SIMULATED DATA" and result["insurance_risk"] == "UNKNOWN"
    assert result["severe_weather_risk_level"] == "SEVERE"
    storm = next(event for event in result["events"] if event["event_type"] == "STORM")
    assert storm["level"] == "SEVERE"
    assert any(i["name"] == "FORECAST_GUST" and i["value"] == 118.0 for i in storm["indicators"])
    assert set(result["agent_results"]) >= {
        "weather_analysis", "insurance_impacts", "claims_impacts", "governance", "final_summary"
    }
    assert result["agent_results"]["claims_impacts"]["claims_volume"] == "UNKNOWN"
    assert "HAIL" in result["not_assessed_events"]
    assert any("SIMULATED DATA" in warning for warning in result["warnings"])
    # a person decides on the Weather Risk chat page; the chat result says so and links to the stored workflow
    assert result["stored_for_dashboard"]
    assert result["dashboard_link"] == f"/?agent=weather_risk_agent&workflow_id={result['workflow_id']}"
    assert "No decision has been made" in result["approval_note"]
    assert SQLiteStore(database).get(result["workflow_id"])["workflow_status"] == "WAITING_FOR_HUMAN_APPROVAL"
    assert runner.payloads["orchestrator"]["user_question"] == "Wie ist das Risiko?"
    serialized = json.dumps(result)  # JSON-safe, and no raw forecast arrays or audit trail
    assert '"hourly"' not in serialized and '"audit"' not in serialized


def test_low_risk_result_needs_no_approval(workflow_env):
    result = run_tool(place="Bern", use_simulated_data=True, simulation_scenario="calm")
    assert result["status"] == "COMPLETED" and not result["human_approval_required"]
    assert "approval_note" not in result and set(result["agent_results"]) == {"weather_analysis"}


def test_real_data_is_the_default_and_simulation_only_on_request(monkeypatch):
    seen = []

    async def capture(info, store, settings, **kwargs):
        seen.append(info.provider)
        return team.create_state(info, settings), False

    monkeypatch.setattr(service, "run_and_persist", capture)
    monkeypatch.delenv("WEATHER_PROVIDER", raising=False)
    run_tool(place="Bern")
    run_tool(place="Bern", use_simulated_data=True)
    assert seen == ["mcp", "simulated"]


def test_unknown_place_is_reported_without_agents(workflow_env):
    _, runner = workflow_env
    result = run_tool(place="Atlantis", use_simulated_data=True)
    assert result["status"] == "INSUFFICIENT_DATA" and runner.calls == []
    assert result["errors"] and result["human_approval_required"] is False


def test_unstorable_result_cannot_be_approved(workflow_env, monkeypatch):
    monkeypatch.setattr(tools, "_store_or_none", lambda: None)
    result = run_tool(place="Bern", use_simulated_data=True, simulation_scenario="storm_severe")
    assert result["status"] == "WAITING_FOR_HUMAN_APPROVAL" and result["stored_for_dashboard"] is False
    assert "dashboard_link" not in result and "cannot be approved" in result["approval_note"]


def test_storage_failure_does_not_lose_the_analysis_unless_strict(workflow_env):
    class Broken:
        def create(self, document):
            raise OSError("disk full")

    info = RequestInfo(place="Bern", provider="simulated", scenario="calm")
    state, persisted = asyncio.run(service.run_and_persist(info, Broken(), load_settings(), best_effort=True))
    assert persisted is False and state.workflow_status == "COMPLETED"
    with pytest.raises(OSError):
        asyncio.run(service.run_and_persist(info, Broken(), load_settings()))


def test_invalid_input_and_configuration_return_errors(workflow_env, monkeypatch):
    assert run_tool(place="Bern", simulation_scenario="tornado")["status"] == "error"
    monkeypatch.setenv("WEATHER_RISK_MAX_RETRIES", "oops")
    result = run_tool(place="Bern", use_simulated_data=True)
    assert result["status"] == "error" and "oops" not in json.dumps(result)


# ---- the agent calls the tool inside a real ADK run ---------------------------------------


def test_agent_calls_the_tool_and_receives_the_compact_result(workflow_env, monkeypatch):
    from google.adk.models import Gemini
    from google.adk.models.llm_response import LlmResponse
    from google.adk.runners import InMemoryRunner
    from google.genai import types

    from app.agent_repo.weather_risk_agent import weather_risk_agent

    requests = []

    async def fake_generate(self, llm_request, stream=False):
        requests.append(llm_request)
        if len(requests) == 1:
            declared = [d.name for tool in llm_request.config.tools or [] for d in tool.function_declarations or []]
            assert declared == ["analyze_weather_risk"]
            part = types.Part(function_call=types.FunctionCall(
                name="analyze_weather_risk",
                args={"place": "Bern", "use_simulated_data": True, "simulation_scenario": "storm_severe"},
            ))
        else:
            response = llm_request.contents[-1].parts[0].function_response.response
            assert response["data_origin"] == "SIMULATED DATA" and "dashboard_link" in response
            assert response["status"] == "WAITING_FOR_HUMAN_APPROVAL"
            part = types.Part(text="Simulierte Daten: SEVERE. Eine Person muss im Dashboard entscheiden.")
        yield LlmResponse(content=types.Content(role="model", parts=[part]))

    monkeypatch.setattr(Gemini, "generate_content_async", fake_generate)

    async def run():
        runner = InMemoryRunner(agent=weather_risk_agent, app_name="weather_risk_chat_test")
        try:
            session = await runner.session_service.create_session(app_name="weather_risk_chat_test", user_id="t")
            message = types.Content(role="user", parts=[types.Part(text="Wetterrisiko in Bern, simulierte Daten, Sturm")])
            return [e async for e in runner.run_async(user_id="t", session_id=session.id, new_message=message)]
        finally:
            await runner.close()

    events = asyncio.run(run())
    assert len(requests) == 2
    assert events[-1].content.parts[0].text.startswith("Simulierte Daten: SEVERE")
