"""Component tests: settings, providers, routing rules, gates, ML adapter, storage and HTTP API."""

import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from google.api_core.exceptions import NotFound, PreconditionFailed

from app.api.v1.weather_risk_router import weather_risk_router
from app.weather_mcp import server
from app.weather_risk import gates, ml, team
from app.weather_risk.events import HazardEvent, detect_events
from app.weather_risk.outputs import ClaimsImpactResult
from app.weather_risk.provider import Forecast, McpWeatherProvider, create_provider
from app.weather_risk.routing import DEFAULT_RULES, plan_topics
from app.weather_risk.settings import Settings, load_settings
from app.weather_risk.simulated import SCENARIOS, SimulatedWeatherProvider
from app.weather_risk.state import WeatherRiskWorkflowState
from app.weather_risk.storage import GCSStore, SQLiteStore, StoreConflict
from app.weather_risk.workflow import validate_current_weather
from tests.test_weather_risk_team import FakeRunner, SETTINGS, run_scenario, valid_output  # noqa: F401


# ---- settings ----------------------------------------------------------------------


def test_settings_defaults_and_environment(monkeypatch):
    for name in list(__import__("os").environ):
        if name.startswith("WEATHER_RISK_") or name == "WEATHER_PROVIDER":
            monkeypatch.delenv(name)
    defaults = load_settings()
    assert (defaults.max_retries, defaults.automation_level, defaults.weather_provider) == (1, 2, "mcp")
    monkeypatch.setenv("WEATHER_RISK_MAX_RETRIES", "3")
    monkeypatch.setenv("WEATHER_RISK_AGENT_TIMEOUT_SECONDS", "12.5")
    monkeypatch.setenv("WEATHER_PROVIDER", "simulated")
    configured = load_settings()
    assert configured.max_attempts == 4 and configured.agent_timeout_seconds == 12.5
    assert configured.weather_provider == "simulated"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("WEATHER_RISK_MAX_RETRIES", "99"), ("WEATHER_RISK_MAX_RETRIES", "x"),
        ("WEATHER_PROVIDER", "unknown"), ("WEATHER_RISK_AUTOMATION_LEVEL", "3"),
        ("WEATHER_RISK_APPROVAL_MIN_LEVEL", "LOW"),
    ],
)
def test_invalid_settings_fail_loudly(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError):
        load_settings()


# ---- providers ---------------------------------------------------------------------


def test_provider_factory_and_interface():
    assert isinstance(create_provider("mcp"), McpWeatherProvider)
    simulated = create_provider("simulated", "heat_high")
    assert simulated.origin == "SIMULATED" and McpWeatherProvider.origin == "REAL"
    with pytest.raises(ValueError):
        create_provider("unknown")
    with pytest.raises(ValueError):
        SimulatedWeatherProvider("no-such-scenario")
    historical = asyncio.run(McpWeatherProvider().get_historical_weather(46.9, 7.4, __import__("datetime").date.today()))
    assert historical["code"] == "not_supported"  # interface exists; no real data yet


def test_simulated_data_is_deterministic_labelled_and_valid():
    provider = SimulatedWeatherProvider("storm_severe")
    first = asyncio.run(provider.get_current_weather("Bern, Switzerland"))
    second = asyncio.run(provider.get_current_weather("bern"))
    assert first["current"]["temperature_2m"] == second["current"]["temperature_2m"] == SCENARIOS["storm_severe"][0]
    assert first["source"] == "SIMULATED DATA" and first["simulated"] and first["data_type"].startswith("simulated")
    weather = validate_current_weather(first)
    assert weather.simulated and weather.location.elevation_m == 549.0
    forecast = Forecast.model_validate(asyncio.run(provider.get_forecast(46.9, 7.4)))
    assert forecast.simulated and max(forecast.hourly.wind_gusts_10m) == 118.0
    assert asyncio.run(provider.get_current_weather("Zürich"))["status"] == "ok"
    assert asyncio.run(provider.get_current_weather("Nirgendwo"))["code"] == "place_not_found"


def test_simulation_flag_must_match_data_type():
    data = asyncio.run(SimulatedWeatherProvider("calm").get_current_weather("Bern"))
    data["simulated"] = False
    with pytest.raises(ValueError):
        validate_current_weather(data)


def test_high_elevation_leaves_gust_rule_unknown():
    result, _ = run_scenario("storm_severe", place="Davos")
    gust = next(i for e in result.detected_weather_risks for i in e.indicators if i.name == "FORECAST_GUST")
    assert gust.level == "UNKNOWN" and gust.value is None
    assert result.severe_weather_risk_level != "SEVERE"
    assert any("FORECAST_GUST" in text for text in result.unknowns)


@pytest.mark.parametrize(("gust", "level"), [(69.9, "LOW"), (70, "MODERATE"), (90, "HIGH"), (110, "SEVERE")])
def test_gust_thresholds_use_meteoswiss_screening(gust, level, monkeypatch):
    monkeypatch.setitem(SCENARIOS, "gust_test", (10.0, 5.0, gust, "test"))
    result, _ = run_scenario("gust_test")
    storm = next(e for e in result.detected_weather_risks if e.event_type == "STORM")
    assert storm.level == level
    assert storm.indicators[-1].rule_origin == "METEOSWISS_INDICATIVE"


def test_unevaluated_events_stay_unknown():
    result, _ = run_scenario("storm_severe")
    assert set(result.unassessed_events) == {"HEAVY_RAIN", "HAIL", "THUNDERSTORM", "SNOW", "FLOOD", "DROUGHT"}
    assert not any(event.event_type in result.unassessed_events for event in result.detected_weather_risks)
    assert any("ohne validierte Regel" in text for text in result.unknowns)


# ---- routing rule map ----------------------------------------------------------------


def event(name, level):
    return HazardEvent(event_type=name, level=level, indicators=[])


def test_rule_map_bundles_shared_topics_for_future_events():
    plan = {p.topic: p.events for p in plan_topics([event("HAIL", "HIGH"), event("HEAVY_RAIN", "HIGH"), event("STORM", "MODERATE")])}
    assert plan["building_impact"] == ["HAIL", "HEAVY_RAIN", "STORM"]
    assert plan["vehicle_impact"] == ["HAIL"] and plan["water_damage_risk"] == ["HEAVY_RAIN"]
    assert list(plan).count("building_impact") == 1


def test_events_below_threshold_or_unknown_create_no_topics():
    assert plan_topics([event("HAIL", "LOW"), event("STORM", "UNKNOWN")]) == []


def test_routing_rules_are_replaceable_without_touching_the_workflow():
    from dataclasses import replace

    rules = replace(DEFAULT_RULES, agents_by_level={**DEFAULT_RULES.agents_by_level, "MODERATE": ("weather_data",)})
    result, runner = run_scenario("heat_moderate", rules=rules)
    assert runner.calls == ["weather_data"]


# ---- gates and output checks ---------------------------------------------------------


def test_claims_relevance_cannot_exceed_weather_level():
    output = valid_output("claims", {"severe_weather_risk_level": "HIGH"})
    gates.check_claims_result(output, "HIGH")
    with pytest.raises(gates.OutputRejected):
        gates.check_claims_result(output, "MODERATE")
    with pytest.raises(ValueError):
        ClaimsImpactResult.model_validate({**output.model_dump(), "claims_volume": "42"})


def test_confidence_cap_follows_data_quality():
    good = gates.DataQuality(status="GOOD", checks=[])
    assert gates.confidence_cap(good, simulated=False) == "MEDIUM"
    assert gates.confidence_cap(good, simulated=True) == "LOW"
    assert gates.confidence_cap(gates.DataQuality(status="PARTIAL", checks=[]), False) == "LOW"
    assert gates.confidence_cap(gates.DataQuality(status="INSUFFICIENT", checks=[]), False) == "UNKNOWN"


def test_agent_confidence_above_data_quality_is_rejected():
    result, runner = run_scenario("heat_high", runner=FakeRunner())
    payload = dict(runner.payloads["weather_risk"], max_allowed_confidence="LOW")
    output = valid_output("weather_risk", payload)
    output.assessments[0].confidence = "HIGH"
    with pytest.raises(gates.OutputRejected):
        gates.check_risk_result(output, result.detected_weather_risks, "LOW", None)


# ---- optional ML model ----------------------------------------------------------------


class StubModel:
    name, version = "StubClassifier", "1"

    def predict(self, features):
        assert set(features) == set(ml.FEATURE_NAMES)
        return ml.MLPrediction(model_name=self.name, model_version=self.version, label="STORM_LIKELY", score=0.8)


def test_workflow_works_without_ml_and_skips_the_node():
    result, _ = run_scenario("heat_moderate")
    assert result.ml_prediction is None and result.node("ml_assessment").status == "SKIPPED"
    assert result.workflow_status == "COMPLETED"


def test_ml_prediction_is_passed_through_unchanged():
    result, runner = run_scenario("storm_severe", model=StubModel())
    assert result.ml_prediction.label == "STORM_LIKELY"
    assert runner.payloads["weather_risk"]["ml_prediction"]["label"] == "STORM_LIKELY"
    assert result.weather_risk_assessment.ml_label_reported == "STORM_LIKELY"
    assert result.severe_weather_risk_level == "SEVERE"  # the ML label never changes the rule-based level


def test_agent_cannot_report_a_different_ml_label():
    def altered(call):
        output = valid_output("weather_risk", runner.payloads["weather_risk"])
        output.ml_label_reported = "NO_RISK"
        return output

    runner = FakeRunner(behaviors={"weather_risk": altered})
    result, _ = run_scenario("storm_severe", runner=runner, model=StubModel())
    assert result.workflow_status == "FAILED" and result.weather_risk_assessment is None


def test_ml_failure_does_not_stop_the_workflow():
    class Broken(StubModel):
        def predict(self, features):
            raise RuntimeError("model crashed")

    result, _ = run_scenario("heat_moderate", model=Broken())
    assert result.workflow_status == "COMPLETED"
    assert result.node("ml_assessment").status == "FAILED"
    assert any(e.kind == "ML_MODEL_FAILURE" for e in result.errors)
    assert any("ML-Modell" in w for w in result.warnings)


def test_joblib_adapter_loads_a_real_model(tmp_path):
    joblib = pytest.importorskip("joblib")
    sklearn_tree = pytest.importorskip("sklearn.tree")
    model = sklearn_tree.DecisionTreeClassifier().fit(
        [[0] * len(ml.FEATURE_NAMES), [1] * len(ml.FEATURE_NAMES)], ["CALM", "STORMY"]
    )
    path = tmp_path / "model.joblib"
    joblib.dump(model, path)
    result, _ = run_scenario("heat_moderate", settings=Settings(
        max_retries=1, agent_timeout_seconds=5, workflow_timeout_seconds=30, ml_model_path=str(path)
    ))
    assert result.ml_prediction.label in ("CALM", "STORMY")
    assert result.ml_prediction.model_name == "DecisionTreeClassifier"
    broken, _ = run_scenario("heat_moderate", settings=Settings(
        max_retries=1, agent_timeout_seconds=5, workflow_timeout_seconds=30, ml_model_path=str(tmp_path / "missing.joblib")
    ))
    assert broken.workflow_status == "COMPLETED" and broken.ml_prediction is None


# ---- MCP forecast tool -----------------------------------------------------------------


def test_mcp_forecast_has_24_hours_and_units(monkeypatch):
    start = int(time.time()) // 3600 * 3600
    hourly = {
        "time": [start + h * 3600 for h in range(24)], "temperature_2m": [15.0] * 24,
        "precipitation": [0.0] * 24, "wind_gusts_10m": [20.0] * 24,
    }
    units = {"time": "unixtime", "temperature_2m": "°C", "precipitation": "mm", "wind_gusts_10m": "km/h"}
    requests, real_client = [], httpx.AsyncClient

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={"hourly": hourly, "hourly_units": units})

    monkeypatch.setattr(server.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handle), **kw))
    result = asyncio.run(server.get_hourly_weather_forecast(46.95, 7.45))
    assert Forecast.model_validate(result).hourly.wind_gusts_10m == [20.0] * 24
    assert requests[0].url.params["forecast_hours"] == "24"
    assert asyncio.run(server.get_hourly_weather_forecast(float("nan"), 7))["code"] == "invalid_coordinates"


# ---- storage ----------------------------------------------------------------------------


class FakeGCS:
    def __init__(self):
        self.objects, self.lock = {}, threading.Lock()

    def bucket(self, name):
        return self

    def blob(self, name):
        storage = self

        class Blob:
            generation = None

            def reload(self):
                with storage.lock:
                    if name not in storage.objects:
                        raise NotFound("missing")
                    self.generation = storage.objects[name][0]

            def download_as_bytes(self, if_generation_match):
                with storage.lock:
                    generation, data = storage.objects[name]
                    if generation != if_generation_match:
                        raise PreconditionFailed("changed")
                    return data.encode()

            def upload_from_string(self, data, content_type, if_generation_match):
                with storage.lock:
                    generation = storage.objects.get(name, (0, ""))[0]
                    if generation != if_generation_match:
                        raise PreconditionFailed("changed")
                    storage.objects[name] = (generation + 1, data)

        return Blob()


def waiting_state():
    state, _ = run_scenario("storm_severe")
    return state


@pytest.mark.parametrize("backend", ["sqlite", "gcs"])
def test_stores_persist_workflow_state_and_compare_and_swap(tmp_path, backend):
    fake = FakeGCS()
    make = (
        (lambda: SQLiteStore(str(tmp_path / "test.sqlite3"))) if backend == "sqlite"
        else (lambda: GCSStore("test", client=fake))
    )
    initial = waiting_state()
    make().create(initial.model_dump(mode="json"))
    restored = WeatherRiskWorkflowState.model_validate(make().get(initial.workflow_id))
    assert restored.workflow_status == "WAITING_FOR_HUMAN_APPROVAL" and restored.simulated

    def decide(action):
        data = make().get(initial.workflow_id)
        data["version"], data["workflow_status"] = 2, action
        try:
            make().update(data, 1)
            return "ok"
        except StoreConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(decide, ["APPROVED", "REJECTED"]))
    assert sorted(outcomes) == ["conflict", "ok"]


def test_stored_workflow_can_be_loaded_after_its_forecast_hour_has_passed():
    state = waiting_state()
    data = json.loads(state.model_dump_json())
    data["forecast"]["hourly"]["time"] = [t - 5 * 3600 for t in data["forecast"]["hourly"]["time"]]
    assert WeatherRiskWorkflowState.model_validate(data).forecast is not None


# ---- HTTP API, authorisation, persistence and the Bern end-to-end case --------------------


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("WEATHER_RISK_DEMO_TOKEN", "test-token")
    monkeypatch.setenv("WEATHER_RISK_SQLITE_PATH", str(tmp_path / "api.sqlite3"))
    for name in ("K_SERVICE", "WEATHER_RISK_STORE", "WEATHER_PROVIDER"):
        monkeypatch.delenv(name, raising=False)
    runner = FakeRunner()

    async def fake_run_agent(name, payload):
        return await runner(name, payload)

    monkeypatch.setattr(team, "run_agent", fake_run_agent)
    app = FastAPI()
    app.include_router(weather_risk_router)
    with TestClient(app) as test_client:
        test_client.runner = runner
        yield test_client


HEADERS = {"X-Weather-Risk-Token": "test-token"}
QUESTION = "Analysiere die aktuelle Wettersituation hinsichtlich möglicher versicherungsrelevanter Wetterrisiken."


def test_bern_end_to_end_with_simulated_data(client):
    response = client.post(
        "/api/v1/weather-risk/team", headers=HEADERS,
        json={"place": "Bern, Switzerland", "question": QUESTION, "data_source": "simulated", "scenario": "storm_severe"},
    )
    assert response.status_code == 200
    state = response.json()
    assert state["location"] == "Bern, Bern" and state["simulated"] is True
    assert "SIMULATED DATA" in state["weather_data_source"]
    assert any("SIMULATED DATA" in warning for warning in state["warnings"])
    assert state["severe_weather_risk_level"] == "SEVERE" and state["insurance_risk"] == "UNKNOWN"
    assert state["workflow_status"] == "WAITING_FOR_HUMAN_APPROVAL" and state["human_approval_required"]
    assert client.runner.payloads["orchestrator"]["user_question"] == QUESTION
    assert state["final_summary"]["analysis_goal"] == "Risikoanalyse"
    stored = client.get(f"/api/v1/weather-risk/team/{state['workflow_id']}", headers=HEADERS)
    assert stored.json() == state  # reloaded unchanged


def test_error_case_invalid_place_via_api(client):
    response = client.post(
        "/api/v1/weather-risk/team", headers=HEADERS, json={"place": "Xyzortunbekannt123", "data_source": "simulated"}
    )
    state = response.json()
    assert state["workflow_status"] == "INSUFFICIENT_DATA" and state["errors"][0]["kind"] == "PLACE_NOT_RESOLVED"
    assert client.runner.calls == []


def test_endpoints_enforce_a_configured_token_and_are_open_without_one(client, monkeypatch):
    body = {"place": "Bern", "data_source": "simulated"}
    assert client.post("/api/v1/weather-risk/team", json=body).status_code == 401
    assert client.post("/api/v1/weather-risk/team", json=body, headers={"X-Weather-Risk-Token": "wrong"}).status_code == 401
    assert client.post("/api/v1/weather-risk/team", json={**body, "scenario": "bad"}, headers=HEADERS).status_code == 422
    monkeypatch.delenv("WEATHER_RISK_DEMO_TOKEN")  # no token configured: works without any header
    created = client.post("/api/v1/weather-risk/team", json={**body, "scenario": "storm_severe"})
    assert created.status_code == 200
    state = created.json()
    base = f"/api/v1/weather-risk/team/{state['workflow_id']}"
    assert client.get(base).status_code == 200
    decided = client.post(base + "/approval", json={"action": "APPROVE", "expected_version": state["version"]})
    assert decided.status_code == 200 and decided.json()["human_decisions"][0]["note"] == "keine Identität erfasst"


def test_invalid_configuration_is_reported_not_ignored(client, monkeypatch):
    monkeypatch.setenv("WEATHER_RISK_MAX_RETRIES", "oops")
    response = client.post("/api/v1/weather-risk/team", json={"place": "Bern"}, headers=HEADERS)
    assert response.status_code == 503 and "oops" not in response.text


@pytest.mark.parametrize(("action", "status"), [("APPROVE", "APPROVED"), ("REJECT", "REJECTED")])
def test_approval_decisions_persist_and_are_final(client, action, status):
    created = client.post(
        "/api/v1/weather-risk/team", headers=HEADERS,
        json={"place": "Bern", "data_source": "simulated", "scenario": "storm_severe"},
    ).json()
    url = f"/api/v1/weather-risk/team/{created['workflow_id']}/approval"
    request = {"action": action, "expected_version": created["version"]}
    assert client.post(url, json=request).status_code == 401
    decided = client.post(url, json=request, headers=HEADERS)
    assert decided.status_code == 200 and decided.json()["workflow_status"] == status
    assert client.get(f"/api/v1/weather-risk/team/{created['workflow_id']}", headers=HEADERS).json()["workflow_status"] == status
    assert client.post(url, json=request, headers=HEADERS).status_code == 409  # replayed
    assert client.post(url, json={**request, "expected_version": 99}, headers=HEADERS).status_code == 409


def test_reanalysis_creates_a_linked_workflow_with_the_same_request(client):
    created = client.post(
        "/api/v1/weather-risk/team", headers=HEADERS,
        json={"place": "Bern", "data_source": "simulated", "scenario": "storm_severe", "question": "Was ist los?"},
    ).json()
    base = f"/api/v1/weather-risk/team/{created['workflow_id']}"
    assert client.post(base + "/reanalysis", headers=HEADERS).status_code == 409  # not requested yet
    client.post(base + "/approval", headers=HEADERS, json={"action": "REQUEST_REANALYSIS", "expected_version": created["version"]})
    successor = client.post(base + "/reanalysis", headers=HEADERS).json()
    assert successor["workflow_id"] != created["workflow_id"]
    assert successor["request"] == created["request"]
    assert any(created["workflow_id"] in event["detail"] for event in successor["audit"])
    assert client.post(base + "/reanalysis", headers=HEADERS).status_code == 409  # only once


def test_legacy_endpoint_still_exists(client, monkeypatch):
    from app.weather_risk import workflow

    async def fake_fetch(place):
        return {"status": "error", "message": "Ort nicht gefunden"}

    monkeypatch.setattr(workflow, "fetch_weather", fake_fetch)
    response = client.post("/api/v1/weather-risk", json={"place": "Bern"})
    assert response.status_code == 200 and response.json()["status"] == "INSUFFICIENT_DATA"
