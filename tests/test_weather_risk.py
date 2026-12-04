import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.weather_risk_router import weather_risk_router
from app.weather_risk import workflow


def weather_data(temperature=15.0, wind=5.0, age_minutes=0):
    timestamp = datetime.now(ZoneInfo("Europe/Zurich")) - timedelta(minutes=age_minutes)
    return {
        "status": "ok",
        "source": "Open-Meteo",
        "source_url": "https://open-meteo.com/",
        "data_type": "modelled current conditions",
        "timezone": "Europe/Zurich",
        "location": {
            "name": "Bern", "canton": "Bern", "country": "CH",
            "latitude": 46.95, "longitude": 7.45,
        },
        "current": {
            "time": timestamp.isoformat(timespec="minutes"),
            "temperature_2m": temperature,
            "wind_speed_10m": wind,
        },
        "units": {"temperature_2m": "°C", "wind_speed_10m": "km/h"},
    }


@pytest.mark.parametrize(
    ("temperature", "wind", "levels"),
    [
        (29.9, 39.9, ("LOW", "LOW", "LOW")),
        (30.0, 40.0, ("MODERATE", "LOW", "MODERATE")),
        (35.0, 60.0, ("HIGH", "LOW", "HIGH")),
        (0.0, 0.0, ("LOW", "MODERATE", "LOW")),
        (-10.0, 0.0, ("LOW", "HIGH", "LOW")),
    ],
)
def test_demo_thresholds(temperature, wind, levels):
    weather = workflow.Weather.model_validate(weather_data(temperature, wind))
    risks = workflow.assess_indicators(weather)
    assert tuple(risk.level for risk in risks) == levels


@pytest.mark.parametrize(
    ("temperature", "expected_level", "expected_agents"),
    [
        (15.0, "LOW", ["demo_weather_analyst"]),
        (30.0, "MODERATE", ["demo_weather_analyst", "demo_insurance_analyst"]),
        (-10.0, "HIGH", ["demo_weather_analyst", "demo_insurance_analyst"]),
    ],
)
def test_workflow_routes_agents_by_demo_rules(monkeypatch, temperature, expected_level, expected_agents):
    calls = []

    async def fake_fetch(place):
        assert place == "Bern"
        return weather_data(temperature)

    async def fake_agent(agent, payload, schema):
        calls.append(agent.name)
        assert payload["risks"][0]["value"] == temperature
        if schema is workflow.WeatherInterpretation:
            return schema(summary="Modellierte Wetterdaten.", unknowns=["Prognose"])
        return schema(
            possible_impacts=["Mögliche Auswirkungen"], precautionary_options=[],
            unknowns=["Exposition"],
        )

    monkeypatch.setattr(workflow, "fetch_weather", fake_fetch)
    monkeypatch.setattr(workflow, "run_agent", fake_agent)
    result = asyncio.run(workflow.analyze("Bern"))
    assert result.status == "COMPLETED"
    assert result.assessed_level == expected_level
    assert result.confidence == "UNKNOWN"
    assert "Hagel" in result.unsupported_risks
    assert calls == expected_agents
    assert result.steps[-1].status == ("SKIPPED" if expected_level == "LOW" else "COMPLETED")


@pytest.mark.parametrize("problem", ["stale", "missing", "units", "not_found"])
def test_quality_gate_stops_without_calling_agents(monkeypatch, problem):
    data = weather_data(age_minutes=120 if problem == "stale" else 0)
    if problem == "missing":
        del data["current"]["temperature_2m"]
    if problem == "units":
        data["units"]["wind_speed_10m"] = "mph"
    if problem == "not_found":
        data = {"status": "error", "code": "place_not_found", "message": "Ort nicht gefunden"}

    async def fake_fetch(place):
        return data

    async def unexpected_agent(*args):
        pytest.fail("No agent should run when weather data is invalid")

    monkeypatch.setattr(workflow, "fetch_weather", fake_fetch)
    monkeypatch.setattr(workflow, "run_agent", unexpected_agent)
    result = asyncio.run(workflow.analyze("Bern"))
    assert result.status == "INSUFFICIENT_DATA"
    assert result.assessed_level == "UNKNOWN"
    assert not result.risks
    assert result.steps[-1].status == "FAILED"


def test_agent_failure_is_not_reported_as_success(monkeypatch):
    async def fake_fetch(place):
        return weather_data()

    async def failed_agent(*args):
        raise ValueError("Invalid agent output")

    monkeypatch.setattr(workflow, "fetch_weather", fake_fetch)
    monkeypatch.setattr(workflow, "run_agent", failed_agent)
    result = asyncio.run(workflow.analyze("Bern"))
    assert result.status == "FAILED"
    assert result.steps[-1].name == "Wetter-Agent"
    assert result.steps[-1].status == "FAILED"
    assert result.errors


def test_workflow_mcp_client_reports_invalid_place():
    result = asyncio.run(workflow.fetch_weather("x"))
    assert result["status"] == "error"
    assert result["code"] == "invalid_place"


def test_http_endpoint_returns_workflow_result(monkeypatch):
    async def fake_fetch(place):
        return {"status": "error", "message": "Ort nicht gefunden"}

    monkeypatch.setattr(workflow, "fetch_weather", fake_fetch)
    app = FastAPI()
    app.include_router(weather_risk_router)
    with TestClient(app) as client:
        response = client.post("/api/v1/weather-risk", json={"place": "Bern"})
        assert response.status_code == 200
        assert response.json()["status"] == "INSUFFICIENT_DATA"
        assert response.json()["assessed_level"] == "UNKNOWN"
        assert client.post("/api/v1/weather-risk", json={"place": " "}).status_code == 422
