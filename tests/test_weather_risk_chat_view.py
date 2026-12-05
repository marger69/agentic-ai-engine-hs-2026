"""Weather Risk Management KI-Agent in the chat: registration, flow in the chat, human approval.

Since the i18n change the server sends codes (message codes with parameters, English status /
level / verdict codes); the browser translates them. These tests therefore check codes, and
tests/test_i18n.py checks that every code has a translation in all four languages.

No LLM and no weather API are called: agents are replaced by ``FakeRunner`` and every run uses
the SIMULATED weather provider. The numbered tests follow the change request (tests 1–10).
"""

import json

import pytest
from fastapi.testclient import TestClient

from app.agent_repo import agent_registry
from app.api.fastapi_app import create_app
from app.weather_risk import team
from app.weather_risk.chat_events import NO_FALLBACK, STEP_NAMES, WorkflowEvent
from app.weather_risk.state import WORKFLOW_NODES
from tests.test_weather_risk_team import FakeRunner

STREAM = "/api/v1/weather-risk/team/stream"
TEAM = "/api/v1/weather-risk/team"
AGENT = "weather_risk_agent"
ORDER = [name for name, _, _ in WORKFLOW_NODES]
AI_STEPS = [name for name, _, kind in WORKFLOW_NODES if kind == "AGENT"]


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("WEATHER_RISK_SQLITE_PATH", str(tmp_path / "chat.sqlite3"))
    for name in (
        "K_SERVICE", "WEATHER_RISK_STORE", "WEATHER_PROVIDER", "WEATHER_RISK_DEMO_TOKEN",
        "WEATHER_RISK_MAX_RETRIES", "WEATHER_RISK_MAX_REANALYSES",
    ):
        monkeypatch.delenv(name, raising=False)
    runner = FakeRunner()

    async def fake_run_agent(name, payload):
        return await runner(name, payload)

    monkeypatch.setattr(team, "run_agent", fake_run_agent)
    with TestClient(create_app()) as test_client:
        test_client.runner = runner
        yield test_client


def sse(response) -> list[WorkflowEvent]:
    """Parse a text/event-stream body; every event must validate against the schema."""
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = []
    for block in response.text.split("\n\n"):
        data = [line[6:] for line in block.splitlines() if line.startswith("data: ")]
        if data:
            events.append(WorkflowEvent.model_validate(json.loads("\n".join(data))))
    return events


def start(client, scenario, place="Bern") -> list[WorkflowEvent]:
    return sse(client.post(STREAM, json={"place": place, "data_source": "simulated", "scenario": scenario}))


def steps(events, step_id=None):
    return [e for e in events if e.event == "STEP_STATUS_CHANGED" and (step_id is None or e.step_id == step_id)]


def final(events, step_id):
    return steps(events, step_id)[-1]


def outcome(events):
    assert events[-1].event == "WORKFLOW_FINISHED"
    return events[-1].outcome


def decide(client, result, action, comment=""):
    return client.post(
        f"{TEAM}/{result.workflow_id}/approval",
        json={"action": action, "expected_version": result.version, "comment": comment},
    )


# ---- 1–2: registered next to the chat like the Welcome Agent; old entry points redirect ----


def test_1_agent_is_registered_next_to_the_chat_like_the_welcome_agent(client):
    agents = {a["id"]: a for a in client.get("/api/v1/agents").json()["agents"]}
    weather, welcome = agents[AGENT], agents["greeting_agent"]
    assert set(weather) == set(welcome)  # same registration, same fields
    assert weather["name"] == "Weather Risk Management KI-Agent"
    assert weather["description"] == (
        "Analysiert Wetterrisiken für einen Ort und zeigt mögliche versicherungsrelevante "
        "Auswirkungen mit menschlicher Freigabe."
    )
    assert weather["greeting"] == "Bitte gib einen Ort ein (z. B. Bern)."
    assert weather["chat_mode"] == "workflow" and welcome["chat_mode"] == "llm"
    assert agent_registry.AGENT_REGISTRY[AGENT]["agent"] is not None
    # the chat page lists every agent from /api/v1/agents and sends a workflow agent's input to the stream
    page = client.get("/")
    assert page.status_code == 200
    assert "/static/js/weather_risk_chat.js" in page.text and 'id="wr-options"' in page.text
    chat_js = client.get("/static/js/chat.js").text
    assert "!a.page" not in chat_js  # no agent is filtered out of the list
    assert 'chat_mode === "workflow"' in chat_js and "WeatherRiskChat.start(place, " in chat_js
    # selecting the agent over the WebSocket works exactly like the Welcome Agent
    with client.websocket_connect("/api/v1/ws/chat") as ws:
        assert ws.receive_json()["type"] == "agent_ready"
        ws.send_json({"action": "select_agent", "agent_id": AGENT})
        ready = ws.receive_json()
        assert ready == {"type": "agent_ready", "agent_id": AGENT, "session_id": ready["session_id"]}


def test_2_old_entry_points_are_removed_or_redirect_to_the_agent(client):
    for url in ("/static/weather_risk.html", "/weather-risk", "/agents/weather-risk"):
        response = client.get(url, follow_redirects=False)
        assert response.status_code == 307 and response.headers["location"] == f"/?agent={AGENT}"
    linked = client.get("/weather-risk?id=0f8fad5b-d9cb-469f-a165-70867728950e", follow_redirects=False)
    assert linked.headers["location"] == f"/?agent={AGENT}&workflow_id=0f8fad5b-d9cb-469f-a165-70867728950e"
    assert client.get("/agents", follow_redirects=False).headers["location"] == "/"
    for removed in ("/static/weather_risk_chat.html", "/static/agents.html", "/static/css/agents.css"):
        assert client.get(removed).status_code == 404


# ---- 3–4: the flow in the chat ----------------------------------------------------------------


def test_3_place_starts_the_workflow_and_steps_appear_in_order(client):
    events = start(client, "storm_severe", place="Bern")
    assert events[0].event == "WORKFLOW_STARTED"
    assert events[0].message.code == "message.started" and events[0].message.params["place"] == "Bern"
    assert events[-1].event == "WORKFLOW_FINISHED"
    assert [e.sequence for e in events] == list(range(1, len(events) + 1))
    assert len({e.workflow_id for e in events}) == 1
    # the plan announces every step once, in the order of the workflow engine
    assert [s.step_id for s in events[0].steps] == ORDER
    started = [e.step_id for e in steps(events) if e.status == "RUNNING" and e.retries == 0]
    assert started == sorted(started, key=ORDER.index)
    # the routing decision comes from the code and is shown right after the router step
    router_done = next(i for i, e in enumerate(events) if e.step_id == "risk_router" and e.status == "COMPLETED")
    assert events[router_done + 1].event == "ROUTING_DECISION"
    routing = events[router_done + 1].message
    assert routing.code == "message.routing_approval" and routing.params["level"] == "SEVERE"
    for name in ORDER:
        assert final(events, name).status in ("COMPLETED", "SKIPPED", "WAITING", "FAILED")
    # short results and details (no chain-of-thought: only a short reasoning summary)
    assert final(events, "fetch_weather").summary.code == "summary.fetch_ok"
    risk = final(events, "weather_risk_agent")
    assert risk.summary.code == "summary.agent_weather_risk" and risk.summary.params["level"] == "SEVERE"
    assert risk.summary.params["events"] and risk.summary.params["confidence"]
    assert risk.result.evidence and risk.result.unknowns and risk.result.confidence and risk.result.data_source
    claims = final(events, "claims_impact").summary
    assert claims.code == "summary.agent_claims" and claims.params == {"relevance": "HIGH", "volume": "UNKNOWN"}
    devil = final(events, "devils_advocate")
    assert devil.summary.code == "summary.agent_devils_advocate"
    assert devil.summary.params["verdict"] == "MONITOR_SITUATION" and devil.text


def test_4_every_ai_agent_is_typed_ai_agent_and_code_steps_are_marked(client):
    # The server sends the English agent name and the step type; the browser builds the display
    # name per language ("… KI-Agent" / "… AI Agent" / "Agent IA …" / "… AIエージェント", "(Code)").
    plan = {s.step_id: s for s in start(client, "calm")[0].steps}
    for name in ORDER:
        expected = "AI AGENT" if name in AI_STEPS else ("HUMAN" if name == "human_gate" else ("CODE", "ML"))
        assert plan[name].step_type in expected, name
        assert plan[name].step_name == STEP_NAMES[name]
    assert STEP_NAMES["weather_analysis"] == "Weather Data Analyst"
    de = json.loads(client.get("/static/i18n/locales/de.json").text)
    assert de["agent"]["pattern"] == "{name} KI-Agent" and de["workflow"]["code_suffix"] == "(Code)"
    assert [de["status"][s] for s in ("PENDING", "RUNNING", "COMPLETED", "SKIPPED", "FAILED", "WAITING")] == [
        "Wartend", "Läuft", "Erledigt", "Übersprungen", "Fehler", "Freigabe nötig",
    ]
    script = client.get("/static/js/weather_risk_chat.js").text
    assert "STATUS_ICON" in script and 'label("status", value)' in script  # icon + text, not only colour


# ---- 5–6: routing decides what runs ----------------------------------------------------------


def test_5_low_risk_skips_impact_agents_with_reason_and_needs_no_approval(client):
    events = start(client, "calm")
    for step in ("weather_risk_agent", "insurance_impact", "claims_impact", "prevention", "orchestrator_summary"):
        skipped = final(events, step)
        assert skipped.status == "SKIPPED"
        assert skipped.summary.code == "summary.skipped_routing" and skipped.summary.params == {"level": "LOW"}
    gate = final(events, "human_gate")
    assert gate.status == "SKIPPED" and gate.summary.code.startswith("approval.not_required")
    result = outcome(events)
    assert result.workflow_status == "COMPLETED" and not result.human_approval_required
    assert result.approval.code.startswith("approval.not_required")


@pytest.mark.parametrize("scenario,level", [("heat_high", "HIGH"), ("storm_severe", "SEVERE")])
def test_6_high_and_severe_run_parallel_agents_and_ask_for_approval(client, scenario, level):
    client.runner.delay = 0.02
    events = start(client, scenario)
    impact = ("insurance_impact", "claims_impact", "prevention")
    plan = {s.step_id: s.parallel_group for s in events[0].steps}
    assert all(plan[step] == "impact" for step in impact)
    positions = {(e.step_id, e.status): i for i, e in enumerate(events) if e.step_id in impact}
    assert max(positions[(s, "RUNNING")] for s in impact) < min(positions[(s, "COMPLETED")] for s in impact)
    assert client.runner.peak >= 3  # the three impact agents ran at the same time
    assert final(events, "human_gate").status == "WAITING"
    result = outcome(events)
    assert result.workflow_status == "WAITING_FOR_HUMAN_APPROVAL" and result.overall_level == level
    # content of the approval card
    assert result.summary and result.measures and result.devils_advocate_verdict == "MONITOR_SITUATION"
    assert result.confidence and result.data_quality
    assert result.approval.code.startswith("approval.required")
    de = json.loads(client.get("/static/i18n/locales/de.json").text)["approval"]
    assert de["note"] == "Die KI unterstützt die Entscheidung. Es wird keine Kundenkommunikation automatisch versendet."
    assert (de["approve"], de["reject"], de["reanalyze"], de["comment"]) == (
        "Freigeben", "Ablehnen", "Neu analysieren", "Kommentar (optional)")
    script = client.get("/static/js/weather_risk_chat.js").text
    assert all(key in script for key in ("approval.approve", "approval.reject", "approval.reanalyze", "approval.comment"))
    assert "b.disabled = true" in script  # buttons are disabled after the decision


# ---- 7–9: the human decision -------------------------------------------------------------------


def test_7_approve_completes_with_decision_time_and_comment_in_the_audit_trail(client):
    result = outcome(start(client, "storm_severe"))
    calls = len(client.runner.calls)
    response = decide(client, result, "APPROVE", "Plausibel, Lage beobachten.")
    assert response.status_code == 200 and response.json()["workflow_status"] == "APPROVED"
    assert len(client.runner.calls) == calls  # nothing else is executed
    audit = [e for e in response.json()["audit"] if e["action"] == "human_decision"][0]
    assert "APPROVE" in audit["detail"] and "Plausibel" in audit["detail"] and audit["time"]
    replayed = client.get(f"{TEAM}/{result.workflow_id}/events").json()
    gate = [e for e in replayed if e["step_id"] == "human_gate" and e["event"] == "STEP_STATUS_CHANGED"][-1]
    assert gate["status"] == "COMPLETED"
    assert gate["summary"] == {"code": "summary.decision", "params": {"action": "APPROVE"}}
    assert replayed[-1]["outcome"]["decisions"][0]["comment"] == "Plausibel, Lage beobachten."
    assert decide(client, result, "APPROVE").status_code == 409  # decided once


def test_8_reject_ends_in_a_controlled_way_without_measures(client):
    result = outcome(start(client, "storm_severe"))
    calls = len(client.runner.calls)
    state = decide(client, result, "REJECT", "Datenlage zu unsicher.").json()
    assert state["workflow_status"] == "REJECTED" and state["successor_workflow_id"] is None
    assert state["human_decisions"][0]["comment"] == "Datenlage zu unsicher."
    assert "keine externe Aktion" in state["audit"][-1]["detail"]
    assert len(client.runner.calls) == calls


def test_9_reanalysis_starts_a_new_run_in_the_chat_and_respects_the_limit(client, monkeypatch):
    monkeypatch.setenv("WEATHER_RISK_MAX_REANALYSES", "1")
    first = outcome(start(client, "storm_severe"))
    assert first.reanalysis_allowed and first.max_reanalyses == 1
    assert decide(client, first, "REQUEST_REANALYSIS", "Bitte erneut prüfen.").status_code == 200
    events = sse(client.post(f"{TEAM}/{first.workflow_id}/reanalysis/stream"))
    assert events[0].event == "WORKFLOW_STARTED" and events[0].previous_workflow_id == first.workflow_id
    second = outcome(events)
    assert second.workflow_id != first.workflow_id and second.reanalysis_round == 1
    assert not second.reanalysis_allowed
    assert client.post(f"{TEAM}/{first.workflow_id}/reanalysis/stream").status_code == 409  # started once
    limited = decide(client, second, "REQUEST_REANALYSIS")
    assert limited.status_code == 409
    assert limited.json()["detail"] == {"code": "REANALYSIS_LIMIT", "params": {"max": 1}}
    assert decide(client, second, "APPROVE").status_code == 200  # the person can still decide


# ---- 10: invalid place ---------------------------------------------------------------------------


@pytest.mark.parametrize("place", ["", "B", "!!", "   ", "x" * 101, "Bern\x00"])
def test_10_invalid_place_gives_a_clear_message_and_starts_no_workflow(client, monkeypatch, place):
    created = []
    monkeypatch.setattr(team, "create_state", lambda *args, **kwargs: created.append(args))
    response = client.post(STREAM, json={"place": place, "data_source": "simulated", "scenario": "calm"})
    assert response.status_code == 422
    assert response.json()["detail"] == {"code": "INVALID_PLACE", "params": {}}
    de = json.loads(client.get("/static/i18n/locales/de.json").text)["errors"]["INVALID_PLACE"]
    assert de.startswith("Ungültiger Ort. Bitte einen Schweizer Ort oder eine Postleitzahl")
    assert "kein Workflow gestartet" in de
    assert created == [] and client.runner.calls == []


def test_input_validation_step_uses_the_same_rule():
    assert team.input_problem("Bern") is None and team.input_problem("3011") is None
    assert team.input_problem("!!") == "Ungültiger Ort."
    assert team.input_problem("Bern", "x" * 301) == "Frage ist zu lang."


# ---- errors, simulated data and security (unchanged behaviour) ----------------------------------


def test_agent_failure_shows_category_retry_and_no_internals(client):
    client.runner.behaviors["insurance"] = RuntimeError("secret-api-key-123 Traceback")
    response = client.post(STREAM, json={"place": "Bern", "data_source": "simulated", "scenario": "heat_high"})
    events = sse(response)
    assert "secret-api-key-123" not in response.text and "Traceback" not in response.text
    retry = [e for e in steps(events, "insurance_impact") if e.status == "RUNNING" and e.retries == 1]
    assert retry and retry[0].summary.code == "summary.retrying" and retry[0].summary.params["retries"] == 1
    failed = final(events, "insurance_impact")
    assert failed.status == "FAILED" and failed.retries == 1
    assert failed.error.category == "LLM_UNAVAILABLE" and failed.error.fallback == NO_FALLBACK
    assert failed.result is None and outcome(events).workflow_status == "FAILED"
    client.runner.behaviors.clear()
    client.runner.behaviors["orchestrator"] = TimeoutError()
    events = start(client, "heat_high")
    summary = final(events, "orchestrator_summary")
    assert summary.status == "FAILED" and summary.error.category == "AGENT_TIMEOUT"
    assert summary.error.fallback == "fallback.code_summary"
    assert outcome(events).summary_source == "CODE_FALLBACK"


def test_invalid_agent_output_is_never_shown(client):
    client.runner.behaviors["weather_data"] = {"summary": "INVALID-MARKER kostet 5000 CHF", "unknowns": []}
    response = client.post(STREAM, json={"place": "Bern", "data_source": "simulated", "scenario": "calm"})
    events = sse(response)
    assert "INVALID-MARKER" not in response.text
    failed = final(events, "weather_analysis")
    assert failed.status == "FAILED" and failed.error.category == "INVALID_AGENT_OUTPUT" and failed.result is None
    assert outcome(events).workflow_status == "COMPLETED"  # the optional agent falls back


def test_simulated_data_is_labelled(client):
    events = start(client, "calm")
    assert events[0].simulated and outcome(events).simulated
    assert final(events, "fetch_weather").result.data_status == "SIMULATED"
    assert all(e.simulated for e in steps(events) if e.step_id not in ("input_validation", "human_gate"))
    assert "workflow.simulated_banner" in client.get("/static/js/weather_risk_chat.js").text
    de = json.loads(client.get("/static/i18n/locales/de.json").text)
    assert de["workflow"]["simulated_banner"] == "SIMULATED DATA – keine realen Wetterdaten"


def test_decisions_require_a_waiting_workflow_and_no_personal_data(client):
    completed = outcome(start(client, "calm"))
    assert decide(client, completed, "APPROVE").status_code == 409
    missing = client.post(
        f"{TEAM}/0f8fad5b-d9cb-469f-a165-70867728950e/approval", json={"action": "APPROVE", "expected_version": 2},
    )
    assert missing.status_code == 404
    waiting = outcome(start(client, "storm_severe"))
    assert decide(client, waiting, "REJECT", "Rückfrage an max.muster@example.ch").status_code == 422


def test_stream_validates_scenario_and_token(client, monkeypatch):
    assert client.post(STREAM, json={"place": "Bern", "scenario": "bad"}).status_code == 422
    monkeypatch.setenv("WEATHER_RISK_DEMO_TOKEN", "t")
    assert client.post(STREAM, json={"place": "Bern", "data_source": "simulated"}).status_code == 401
