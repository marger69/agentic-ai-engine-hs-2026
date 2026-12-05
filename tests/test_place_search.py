"""Place search ("@Olt" → suggestions) and the hand-over of chosen places to the workflow.

No real geocoder, weather API or LLM: the Open-Meteo search is replaced by a fake, agents by
``FakeRunner``, and runs use SIMULATED data. The browser behaviour (debounce, keyboard, chips,
recent places, accessibility) is tested in tests/test_place_search_browser.py.
"""

import asyncio

import httpx
import pytest

from app.api.v1 import places_router
from app.weather_mcp import server
from app.weather_risk import team, workflow
from app.weather_risk.state import LocationRef, RequestInfo, WeatherRiskWorkflowState
from tests.test_weather_mcp import mock_weather_api  # noqa: F401 (fixture)
from tests.test_weather_risk_chat_view import STREAM, TEAM, client, outcome, sse  # noqa: F401 (fixture)

SEARCH = "/api/v1/places/search"


def om(name, cc, admin1=None, lat=47.0, lon=8.0, country=None):
    return {"name": name, "country_code": cc, "admin1": admin1, "latitude": lat, "longitude": lon,
            "timezone": "Europe/Zurich" if cc == "CH" else "Europe/Berlin", "country": country}


class FakeGeocoder:
    def __init__(self):
        self.calls: list[str] = []
        self.results = {
            "Olt": [om("Oltingen", "DE", "Bayern", country="Deutschland"),
                    om("Olten", "CH", "Solothurn", 47.35, 7.90, "Schweiz"),
                    {"name": "Broken", "country_code": "CH"},  # incomplete → skipped
                    om("Oltingen", "CH", "Basel-Landschaft", 47.43, 7.94, "Schweiz")],
        }

    async def __call__(self, query):
        self.calls.append(query)
        if query == "Fehler":
            raise httpx.ConnectError("geocoder down")
        return self.results.get(query, [om(f"{query}{i}", "CH", "Bern") for i in range(9)] if query == "Many" else [])


@pytest.fixture
def geocoder(monkeypatch):
    fake = FakeGeocoder()
    monkeypatch.setattr(places_router, "search_open_meteo", fake)
    places_router._CACHE.clear()
    return fake


def test_swiss_places_first_with_canton_label_and_flag_data(client, geocoder):  # noqa: F811
    body = client.get(SEARCH, params={"q": "Olt", "source": "real"}).json()
    assert body["source"] == "real"
    results = body["results"]
    assert [r["country"] for r in results] == ["CH", "CH", "DE"]  # CH first, broken entry skipped
    olten = results[0]
    assert olten == {
        "name": "Olten", "admin1": "Solothurn", "admin1_code": "SO", "country": "CH", "country_name": "Schweiz",
        "latitude": 47.35, "longitude": 7.9, "timezone": "Europe/Zurich", "label": "Olten, SO"}
    assert results[1]["label"] == "Oltingen, BL" and results[2]["label"] == "Oltingen, DE"


@pytest.mark.parametrize("admin1,code", [("Kanton Solothurn", "SO"), ("Canton de Genève", "GE"), ("Canton du Jura", "JU"),
                                         ("Cantone Ticino", "TI"), ("Kanton St. Gallen", "SG"), ("Basel-Landschaft", "BL"),
                                         ("Bavaria", None), (None, None)])
def test_canton_codes_also_with_a_prefix(admin1, code):
    assert places_router.canton_code(admin1) == code


def test_labels_as_open_meteo_writes_swiss_names():
    assert places_router.suggestion("Olten", "Kanton Solothurn", "CH", 47.35, 7.9).label == "Olten, SO"
    assert places_router.suggestion("Wil SG", "Kanton St. Gallen", "CH", 47.46, 9.05).label == "Wil SG"
    assert places_router.suggestion("Wil", "Kanton Aargau", "CH", 47.6, 8.1).label == "Wil, AG"


def test_at_most_six_results_cache_and_limits(client, geocoder):  # noqa: F811
    assert len(client.get(SEARCH, params={"q": "Many", "source": "real"}).json()["results"]) == 6
    client.get(SEARCH, params={"q": "many", "source": "real"})
    assert geocoder.calls == ["Many"]  # second (case-insensitive) query from the cache
    assert client.get(SEARCH, params={"q": "O"}).status_code == 422  # from 2 characters
    assert client.get(SEARCH, params={"q": "x" * 61}).status_code == 422
    assert client.get(SEARCH, params={"q": "Zzz", "source": "real"}).json()["results"] == []


def test_geocoder_error_is_a_code_and_the_api_stays_usable(client, geocoder, caplog):  # noqa: F811
    response = client.get(SEARCH, params={"q": "Fehler", "source": "real"})
    assert response.status_code == 503 and response.json()["detail"] == {"code": "GEOCODING_UNAVAILABLE", "params": {}}
    assert "Fehler" not in caplog.text  # no query text in the logs
    assert client.get(SEARCH, params={"q": "Olt", "source": "real"}).status_code == 200


@pytest.mark.parametrize("query,expected", [("Gen", ["Genf, GE"]), ("ベル", ["Bern, BE"]), ("zur", ["Zürich, ZH"]),
                                            ("Atl", [])])
def test_simulated_source_suggests_the_simulated_places(client, geocoder, query, expected):  # noqa: F811
    body = client.get(SEARCH, params={"q": query, "source": "simulated"}).json()
    assert [r["label"] for r in body["results"]] == expected and geocoder.calls == []


def test_chosen_place_with_question_and_coordinates_reaches_the_workflow(client):  # noqa: F811
    location = {"name": "Bern", "admin1": "Bern", "country": "CH", "latitude": 46.948, "longitude": 7.447,
                "timezone": "Europe/Zurich"}
    events = sse(client.post(STREAM, json={
        "place": "Bern", "question": "Wie hoch ist das Sturmrisiko morgen in Bern?", "data_source": "simulated",
        "scenario": "storm_severe", "locations": [location]}))
    result = outcome(events)
    state = WeatherRiskWorkflowState.model_validate(client.get(f"{TEAM}/{result.workflow_id}").json())
    assert state.request.location == LocationRef(**location)
    assert state.request.question == "Wie hoch ist das Sturmrisiko morgen in Bern?"
    entry = [a for a in state.audit if a.action == "input_validation"][0]
    assert "Ortssuche=Bern/CH (46.9480, 7.4470)" in entry.detail
    assert client.runner.payloads["orchestrator"]["user_question"] == "Wie hoch ist das Sturmrisiko morgen in Bern?"


@pytest.mark.parametrize("bad", [{"latitude": 200}, {"country": "Schweiz"}, {"name": ""}])
def test_invalid_locations_are_rejected(client, bad):  # noqa: F811
    location = {"name": "Bern", "country": "CH", "latitude": 46.9, "longitude": 7.4, **bad}
    response = client.post(STREAM, json={"place": "Bern", "data_source": "simulated", "locations": [location]})
    assert response.status_code == 422


def test_coordinates_go_to_the_weather_tool_only_for_swiss_places(monkeypatch):
    calls = []

    async def fake_tool(name, arguments):
        calls.append(arguments)
        return {"status": "error", "code": "place_not_found", "message": "x"}

    monkeypatch.setattr(workflow, "call_weather_tool", fake_tool)
    swiss = RequestInfo(place="Wil", location=LocationRef(name="Wil", country="CH", latitude=47.46, longitude=9.05))
    asyncio.run(workflow.fetch_weather(swiss.place, **team.near(swiss)))
    assert calls[-1] == {"place": "Wil", "latitude": 47.46, "longitude": 9.05}
    foreign = RequestInfo(place="Paris", location=LocationRef(name="Paris", country="FR", latitude=48.85, longitude=2.35))
    assert team.near(foreign) == {} and team.near(RequestInfo(place="Bern")) == {}
    asyncio.run(workflow.fetch_weather("Bern"))
    assert calls[-1] == {"place": "Bern"}


def _wil_responses():
    return [
        httpx.Response(200, json={"results": [
            {"id": 1, "name": "Wil", "admin1": "St. Gallen", "country_code": "CH", "feature_code": "PPLA3",
             "latitude": 47.4615, "longitude": 9.0455},
            {"id": 2, "name": "Wil", "admin1": "Zürich", "country_code": "CH", "feature_code": "PPL",
             "latitude": 47.6050, "longitude": 8.5070},
        ]}),
        httpx.Response(200, json={
            "timezone": "Europe/Zurich",
            "current": {"time": "2026-12-04T12:00", "temperature_2m": 3.2, "relative_humidity_2m": 76,
                        "apparent_temperature": 1.1, "precipitation": 0.0, "weather_code": 3, "wind_speed_10m": 8.5},
            "current_units": {"temperature_2m": "°C", "relative_humidity_2m": "%", "apparent_temperature": "°C",
                              "precipitation": "mm", "weather_code": "wmo code", "wind_speed_10m": "km/h"},
        }),
    ]


def test_mcp_tool_uses_the_chosen_coordinates_for_an_ambiguous_name(mock_weather_api):  # noqa: F811
    requests, responses = mock_weather_api
    responses.extend(_wil_responses())
    result = asyncio.run(server.get_current_swiss_weather("Wil", latitude=47.605, longitude=8.507))
    assert result["status"] == "ok" and result["location"]["canton"] == "Zürich"
    assert requests[1].url.params["latitude"] == "47.605"


def test_mcp_tool_without_coordinates_still_reports_ambiguity(mock_weather_api):  # noqa: F811
    _, responses = mock_weather_api
    responses.extend(_wil_responses()[:1])
    assert asyncio.run(server.get_current_swiss_weather("Wil"))["code"] == "ambiguous_place"
    responses.extend(_wil_responses()[:1])
    far = asyncio.run(server.get_current_swiss_weather("Wil", latitude=46.0, longitude=6.0))
    assert far["code"] == "ambiguous_place"  # coordinates far away from both: no guess
