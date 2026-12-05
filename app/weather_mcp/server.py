"""MCP server exposing current Swiss weather from Open-Meteo."""

import argparse
import asyncio
import logging
import math
import os
import unicodedata
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP

logger = logging.getLogger(__name__)

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
CURRENT_FIELDS = (
    "temperature_2m,relative_humidity_2m,apparent_temperature,"
    "precipitation,weather_code,wind_speed_10m"
)
FORECAST_FIELDS = "temperature_2m,precipitation,wind_gusts_10m"
WEATHER_DESCRIPTIONS = {
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast",
    45: "fog", 48: "depositing rime fog",
    51: "light drizzle", 53: "moderate drizzle", 55: "dense drizzle",
    56: "light freezing drizzle", 57: "dense freezing drizzle",
    61: "slight rain", 63: "moderate rain", 65: "heavy rain",
    66: "light freezing rain", 67: "heavy freezing rain",
    71: "slight snow", 73: "moderate snow", 75: "heavy snow", 77: "snow grains",
    80: "slight rain showers", 81: "moderate rain showers", 82: "violent rain showers",
    85: "slight snow showers", 86: "heavy snow showers",
    95: "thunderstorm", 96: "thunderstorm with slight hail",
    99: "thunderstorm with heavy hail",
}

mcp = FastMCP(
    "Swiss Weather",
    host=os.environ.get("MCP_HOST", "127.0.0.1"),
    port=int(os.environ.get("PORT", "8080")),
    stateless_http=True,
    json_response=True,
)


def _normalized(text: str) -> str:
    return "".join(
        char for char in unicodedata.normalize("NFKD", text.casefold())
        if not unicodedata.combining(char)
    ).strip()


async def _geocode(client: httpx.AsyncClient, place: str, language: str) -> list[dict]:
    response = await client.get(
        GEOCODING_URL,
        params={"name": place, "countryCode": "CH", "count": 100, "language": language},
    )
    response.raise_for_status()
    geocoding = response.json()
    if not isinstance(geocoding, dict):
        raise ValueError("Invalid geocoding response")
    candidates = geocoding.get("results", [])
    if not isinstance(candidates, list) or not all(
        isinstance(candidate, dict) and isinstance(candidate.get("name"), str)
        and isinstance(candidate.get("postcodes", []), list)
        and isinstance(candidate.get("feature_code", ""), str)
        for candidate in candidates
    ):
        raise ValueError("Invalid geocoding results")
    return candidates


def _exact_matches(candidates: list[dict], name: str) -> list[dict]:
    matches = [
        candidate for candidate in candidates
        if candidate.get("country_code") == "CH"
        and (
            _normalized(candidate["name"]) == name
            or name in candidate.get("postcodes", [])
        )
    ]
    populated = [
        candidate for candidate in matches
        if candidate.get("feature_code", "").startswith("PPL")
    ]
    return populated or matches


# A chosen place's coordinates select a same-named candidate within about 10 km.
NEAR_DEGREES = 0.1


def _valid_point(latitude, longitude) -> bool:
    return (
        isinstance(latitude, (int, float)) and isinstance(longitude, (int, float))
        and math.isfinite(latitude) and math.isfinite(longitude)
        and -90 <= latitude <= 90 and -180 <= longitude <= 180
    )


def _distance(candidate: dict, latitude: float, longitude: float) -> float:
    try:
        return math.hypot(float(candidate["latitude"]) - latitude, float(candidate["longitude"]) - longitude)
    except (KeyError, TypeError, ValueError):
        return math.inf


@mcp.tool()
async def get_current_swiss_weather(
    place: str, latitude: float | None = None, longitude: float | None = None,
) -> dict[str, Any]:
    """Get current modelled weather for a Swiss city, town, or postal code.

    Args:
        place: Swiss place name or postal code, optionally followed by a canton.
        latitude: Optional latitude of the intended place (e.g. chosen from a place search);
            only used to pick one of several Swiss places with the same name.
        longitude: Optional longitude of the intended place.
    """
    place = place.strip()
    if len(place) < 2:
        return {"status": "error", "code": "invalid_place", "message": "Enter a Swiss place name or postal code."}

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            name = _normalized(place.split(",", 1)[0])
            matches = _exact_matches(await _geocode(client, place, "de"), name)
            if not matches:
                translations = await asyncio.gather(
                    *(_geocode(client, place, language) for language in ("fr", "it", "en", "ja"))
                )
                unique = {}
                for candidates in translations:
                    for candidate in _exact_matches(candidates, name):
                        key = candidate.get("id") or (
                            candidate.get("name"), candidate.get("latitude"),
                            candidate.get("longitude"),
                        )
                        unique[key] = candidate
                matches = list(unique.values())
            if not matches:
                return {
                    "status": "error",
                    "code": "place_not_found",
                    "message": f"No matching Swiss place was found for '{place}'.",
                }
            if len(matches) > 1 and _valid_point(latitude, longitude):
                nearest = min(matches, key=lambda item: _distance(item, latitude, longitude))
                if _distance(nearest, latitude, longitude) <= NEAR_DEGREES:
                    matches = [nearest]
            if len(matches) > 1:
                return {
                    "status": "error",
                    "code": "ambiguous_place",
                    "message": "Several Swiss locations match. Specify the canton or postal code.",
                    "matches": [
                        {"name": item["name"], "canton": item.get("admin1"),
                         "postcodes": item.get("postcodes", [])}
                        for item in matches
                    ],
                }
            location = matches[0]
            response = await client.get(
                FORECAST_URL,
                params={
                    "latitude": location["latitude"],
                    "longitude": location["longitude"],
                    "current": CURRENT_FIELDS,
                    "timezone": "Europe/Zurich",
                },
            )
            response.raise_for_status()
            weather = response.json()
            current = weather["current"]
            units = weather["current_units"]
            required = ("time", *CURRENT_FIELDS.split(","))
            if not isinstance(current, dict) or not isinstance(units, dict):
                raise ValueError("Invalid current weather response")
            if (
                not isinstance(current.get("time"), str)
                or not isinstance(weather.get("timezone"), str)
                or any(
                    not isinstance(current.get(field), (int, float))
                    or isinstance(current[field], bool)
                    or not isinstance(units.get(field), str)
                    for field in CURRENT_FIELDS.split(",")
                )
                or not isinstance(current["weather_code"], int)
            ):
                raise ValueError("Missing current weather values")
            return {
                "status": "ok",
                "source": "Open-Meteo",
                "source_url": "https://open-meteo.com/",
                "data_type": "modelled current conditions",
                "location": {
                    "name": location["name"],
                    "canton": location.get("admin1"),
                    "country": "CH",
                    "latitude": location["latitude"],
                    "longitude": location["longitude"],
                    "elevation_m": location.get("elevation"),
                },
                "timezone": weather["timezone"],
                "current": {field: current[field] for field in required},
                "weather_description": WEATHER_DESCRIPTIONS.get(
                    current["weather_code"], "unknown weather code"
                ),
                "units": {field: units[field] for field in CURRENT_FIELDS.split(",")},
            }
    except httpx.HTTPError as exc:
        logger.warning("Open-Meteo request failed: %s", exc)
        return {"status": "error", "code": "weather_service_unavailable", "message": "Open-Meteo is unavailable. Please try again later."}
    except (ValueError, KeyError, TypeError) as exc:
        logger.warning("Invalid Open-Meteo response: %s", exc)
        return {"status": "error", "code": "invalid_weather_data", "message": "Open-Meteo returned incomplete or invalid data."}


@mcp.tool()
async def get_hourly_weather_forecast(latitude: float, longitude: float) -> dict[str, Any]:
    """Get 24 hourly modelled forecasts for coordinates of a verified Swiss place."""
    if (
        not math.isfinite(latitude) or not math.isfinite(longitude)
        or not -90 <= latitude <= 90 or not -180 <= longitude <= 180
    ):
        return {"status": "error", "code": "invalid_coordinates", "message": "Invalid coordinates."}
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                FORECAST_URL,
                params={
                    "latitude": latitude,
                    "longitude": longitude,
                    "hourly": FORECAST_FIELDS,
                    "forecast_hours": 24,
                    "timeformat": "unixtime",
                    "timezone": "GMT",
                },
            )
            response.raise_for_status()
            data = response.json()
            hourly, units = data["hourly"], data["hourly_units"]
            fields = ("time", *FORECAST_FIELDS.split(","))
            if not isinstance(hourly, dict) or not isinstance(units, dict):
                raise ValueError("Invalid hourly forecast")
            if any(not isinstance(hourly.get(field), list) for field in fields):
                raise ValueError("Missing hourly forecast arrays")
            if any(len(hourly[field]) != 24 for field in fields):
                raise ValueError("Forecast must contain 24 hours")
            if any(not isinstance(units.get(field), str) for field in fields):
                raise ValueError("Missing forecast units")
            return {
                "status": "ok",
                "source": "Open-Meteo",
                "data_type": "modelled hourly forecast",
                "hourly": {field: hourly[field] for field in fields},
                "units": {field: units[field] for field in fields},
            }
    except httpx.HTTPError as exc:
        logger.warning("Open-Meteo forecast request failed: %s", exc)
        return {"status": "error", "code": "weather_service_unavailable", "message": "Forecast is unavailable."}
    except (ValueError, KeyError, TypeError) as exc:
        logger.warning("Invalid Open-Meteo forecast: %s", exc)
        return {"status": "error", "code": "invalid_forecast_data", "message": "Forecast is incomplete or invalid."}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Swiss weather MCP server")
    parser.add_argument("--transport", choices=("stdio", "streamable-http"), default="stdio")
    args = parser.parse_args()
    mcp.run(transport=args.transport)
