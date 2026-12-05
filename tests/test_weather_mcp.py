import asyncio
import sys
from pathlib import Path

import httpx
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.weather_mcp import server


@pytest.fixture
def mock_weather_api(monkeypatch):
    requests = []
    responses = []
    real_client = httpx.AsyncClient

    def handle(request):
        requests.append(request)
        return responses.pop(0)

    monkeypatch.setattr(
        server.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handle), **kwargs),
    )
    return requests, responses


def test_current_weather_uses_swiss_location_and_returns_values(mock_weather_api):
    requests, responses = mock_weather_api
    responses.extend([
        httpx.Response(200, json={"results": [
            {"name": "Bernex", "country_code": "CH", "latitude": 1, "longitude": 2},
            {"name": "Bern", "admin1": "Bern", "country_code": "CH",
             "latitude": 46.95, "longitude": 7.45, "elevation": 540},
        ]}),
        httpx.Response(200, json={
            "timezone": "Europe/Zurich",
            "current": {
                "time": "2026-12-04T12:00", "temperature_2m": 3.2,
                "relative_humidity_2m": 76, "apparent_temperature": 1.1,
                "precipitation": 0.0, "weather_code": 3, "wind_speed_10m": 8.5,
            },
            "current_units": {
                "temperature_2m": "°C", "relative_humidity_2m": "%",
                "apparent_temperature": "°C", "precipitation": "mm",
                "weather_code": "wmo code", "wind_speed_10m": "km/h",
            },
        }),
    ])
    result = asyncio.run(server.get_current_swiss_weather("Bern"))
    assert result["status"] == "ok"
    assert result["location"]["name"] == "Bern"
    assert result["location"]["elevation_m"] == 540
    assert result["current"]["temperature_2m"] == 3.2
    assert result["weather_description"] == "overcast"
    assert result["units"]["temperature_2m"] == "°C"
    assert requests[0].url.params["countryCode"] == "CH"
    assert requests[1].url.params["latitude"] == "46.95"
    assert "elevation_m" not in requests[1].url.params


def test_unknown_place_does_not_return_prefix_match(mock_weather_api):
    requests, responses = mock_weather_api
    responses.append(httpx.Response(200, json={"results": [
        {"name": "Bernex", "country_code": "CH", "latitude": 1, "longitude": 2},
    ]}))
    responses.extend(httpx.Response(200, json={}) for _ in range(4))  # fr, it, en, ja
    result = asyncio.run(server.get_current_swiss_weather("Bern"))
    assert result["code"] == "place_not_found"
    assert len(requests) == 5


def test_finds_translated_names_without_accepting_prefixes(mock_weather_api):
    _, responses = mock_weather_api
    responses.extend([
        httpx.Response(200, json={"results": [
            {"id": 1, "name": "Genf", "country_code": "CH", "latitude": 46, "longitude": 6}
        ]}),
        httpx.Response(200, json={"results": [
            {"id": 1, "name": "Genève", "country_code": "CH", "latitude": 46, "longitude": 6}
        ]}),
        httpx.Response(200, json={}),
        httpx.Response(200, json={}),
        httpx.Response(200, json={}),  # ja
        httpx.Response(200, json={
            "timezone": "Europe/Zurich",
            "current": {
                "time": "2026-12-04T12:00", "temperature_2m": 3.2,
                "relative_humidity_2m": 76, "apparent_temperature": 1.1,
                "precipitation": 0.0, "weather_code": 3, "wind_speed_10m": 8.5,
            },
            "current_units": {
                "temperature_2m": "°C", "relative_humidity_2m": "%",
                "apparent_temperature": "°C", "precipitation": "mm",
                "weather_code": "wmo code", "wind_speed_10m": "km/h",
            },
        }),
    ])
    result = asyncio.run(server.get_current_swiss_weather("Genève"))
    assert result["status"] == "ok"
    assert result["location"]["name"] == "Genève"


def test_ambiguous_place_asks_for_canton(mock_weather_api):
    _, responses = mock_weather_api
    responses.append(httpx.Response(200, json={"results": [
        {"name": "Hof", "country_code": "CH", "admin1": "A"},
        {"name": "Hof", "country_code": "CH", "admin1": "B"},
    ]}))
    result = asyncio.run(server.get_current_swiss_weather("Hof"))
    assert result["code"] == "ambiguous_place"
    assert len(result["matches"]) == 2


@pytest.mark.parametrize(
    ("response", "error"),
    [(httpx.Response(503), "weather_service_unavailable"),
     (httpx.Response(200, json={"results": [{"name": "Bern", "country_code": "CH"}]}),
      "invalid_weather_data")],
)
def test_weather_service_errors_are_explicit(mock_weather_api, response, error):
    _, responses = mock_weather_api
    responses.append(response)
    if error == "invalid_weather_data":
        responses.append(httpx.Response(200, json={}))
    result = asyncio.run(server.get_current_swiss_weather("Bern"))
    assert result["status"] == "error"
    assert result["code"] == error


def test_missing_current_weather_is_reported(mock_weather_api):
    requests, responses = mock_weather_api
    responses.extend([
        httpx.Response(200, json={"results": [
            {"name": "Bern", "country_code": "CH", "latitude": 46, "longitude": 7}
        ]}),
        httpx.Response(200, json={"timezone": "Europe/Zurich", "current": {}, "current_units": {}}),
    ])
    result = asyncio.run(server.get_current_swiss_weather("Bern"))
    assert len(requests) == 2
    assert result["code"] == "invalid_weather_data"


def test_mcp_stdio_tool_discovery_and_invalid_place():
    async def run():
        path = Path(server.__file__).resolve()
        params = StdioServerParameters(command=sys.executable, args=[str(path)])
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                assert "get_current_swiss_weather" in [tool.name for tool in tools.tools]
                result = await session.call_tool("get_current_swiss_weather", {"place": "x"})
                assert result.structuredContent["code"] == "invalid_place"

    asyncio.run(run())


def test_summarizer_calls_weather_agent_and_mcp_tool(monkeypatch):
    from google.adk.models import Gemini
    from google.adk.models.llm_response import LlmResponse
    from google.adk.runners import InMemoryRunner
    from google.genai import types
    from app.agent_repo.summaryzer_agent import summaryzer_agent

    calls = []

    async def fake_generate(self, llm_request, stream=False):
        declarations = [
            declaration.name
            for tool in llm_request.config.tools or []
            for declaration in tool.function_declarations or []
        ]
        calls.append(declarations)
        if len(calls) == 1:
            assert "swiss_weather_agent" in declarations
            part = types.Part(function_call=types.FunctionCall(
                name="swiss_weather_agent", args={"request": "Weather in x"}
            ))
        elif len(calls) == 2:
            assert "get_current_swiss_weather" in declarations
            part = types.Part(function_call=types.FunctionCall(
                name="get_current_swiss_weather", args={"place": "x"}
            ))
        elif len(calls) == 3:
            assert "invalid_place" in str(llm_request.contents)
            part = types.Part(text="Please provide a valid Swiss place.")
        else:
            part = types.Part(text="Please provide a valid Swiss place.")
        yield LlmResponse(content=types.Content(role="model", parts=[part]))

    monkeypatch.setattr(Gemini, "generate_content_async", fake_generate)

    async def run():
        runner = InMemoryRunner(agent=summaryzer_agent, app_name="weather_test")
        try:
            session = await runner.session_service.create_session(
                app_name="weather_test", user_id="test"
            )
            events = [
                event async for event in runner.run_async(
                    user_id="test", session_id=session.id,
                    new_message=types.Content(
                        role="user", parts=[types.Part(text="Weather in x")]
                    ),
                )
            ]
            assert events[-1].content.parts[0].text == "Please provide a valid Swiss place."
        finally:
            await runner.close()

    asyncio.run(run())
    assert len(calls) == 4
