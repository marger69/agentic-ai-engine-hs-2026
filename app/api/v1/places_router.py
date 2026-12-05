"""Place search for the chat input ("@Olt" → suggestions) of the Weather Risk Management agent.

The browser never calls the geocoder itself: this endpoint does, so what a person types goes
to one place only, results are checked and cached, and tests need no network.

* Real data: Open-Meteo Geocoding API (free, no key), language=de, count=10. Swiss places
  come first (country code CH), then the rest in the order of the API; at most 6.
* Simulated data: the simulated places and their names in de/en/fr/ja (the same list the
  workflow accepts), so a chosen suggestion always starts a simulated run.

Errors of the geocoder are answered with 503 GEOCODING_UNAVAILABLE; the chat stays usable.
Logs carry no query text.
"""

import logging
import time
import unicodedata
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.weather_risk.settings import load_settings
from app.weather_risk.simulated import PLACE_ALIASES, PLACES

logger = logging.getLogger(__name__)
places_router = APIRouter(prefix="/api/v1", tags=["place search"])

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
MAX_RESULTS = 6
CACHE_SECONDS = 600
CACHE_SIZE = 256

# Canton names as Open-Meteo/GeoNames return them (German and the local forms) → abbreviation.
CANTONS = {
    "zürich": "ZH", "zurich": "ZH", "bern": "BE", "berne": "BE", "luzern": "LU", "uri": "UR",
    "schwyz": "SZ", "obwalden": "OW", "nidwalden": "NW", "glarus": "GL", "zug": "ZG",
    "freiburg": "FR", "fribourg": "FR", "solothurn": "SO", "basel-stadt": "BS",
    "basel-landschaft": "BL", "basel-land": "BL", "schaffhausen": "SH",
    "appenzell ausserrhoden": "AR", "appenzell innerrhoden": "AI", "st. gallen": "SG",
    "sankt gallen": "SG", "graubünden": "GR", "grisons": "GR", "aargau": "AG", "thurgau": "TG",
    "tessin": "TI", "ticino": "TI", "waadt": "VD", "vaud": "VD", "wallis": "VS", "valais": "VS",
    "neuenburg": "NE", "neuchâtel": "NE", "genf": "GE", "genève": "GE", "geneva": "GE", "jura": "JU",
}


class PlaceSuggestion(BaseModel):
    name: str
    admin1: str | None = None
    admin1_code: str | None = None  # Swiss canton abbreviation, e.g. SO
    country: str  # ISO 3166-1 alpha-2, e.g. CH
    country_name: str | None = None
    latitude: float
    longitude: float
    timezone: str | None = None
    label: str  # chip text, e.g. "Olten, SO"


class PlaceSearchResponse(BaseModel):
    query: str
    source: Literal["real", "simulated"]
    results: list[PlaceSuggestion]


def _folded(text: str) -> str:
    return "".join(
        char for char in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(char)
    ).strip()


CANTON_PREFIXES = ("kanton ", "canton de ", "canton du ", "canton d'", "canton des ", "canton ", "cantone ", "chantun ")


def canton_code(admin1: str | None) -> str | None:
    """Abbreviation for a canton name, also with a prefix such as "Kanton Solothurn" (Open-Meteo)."""
    name = (admin1 or "").casefold().strip()
    for prefix in CANTON_PREFIXES:
        if name.startswith(prefix):
            name = name[len(prefix):].strip()
            break
    return CANTONS.get(name)


def _label(name: str, admin1: str | None, country: str) -> tuple[str, str | None]:
    if country == "CH":
        code = canton_code(admin1)
        if code:
            # Open-Meteo already writes some names with the canton ("Wil SG"): no "Wil SG, SG"
            return (name if name.endswith(f" {code}") else f"{name}, {code}"), code
        return (f"{name}, {admin1}" if admin1 else name), None
    return f"{name}, {country}", None


def suggestion(name, admin1, country, latitude, longitude, timezone=None, country_name=None) -> PlaceSuggestion:
    label, code = _label(name, admin1, country)
    return PlaceSuggestion(
        name=name, admin1=admin1, admin1_code=code, country=country, country_name=country_name,
        latitude=latitude, longitude=longitude, timezone=timezone, label=label,
    )


async def search_open_meteo(query: str) -> list[dict]:
    """One geocoding request (replaced by a fake in the tests)."""
    async with httpx.AsyncClient(timeout=5.0) as client:
        response = await client.get(
            GEOCODING_URL, params={"name": query, "count": 10, "language": "de", "format": "json"},
        )
        response.raise_for_status()
        body = response.json()
    if not isinstance(body, dict):
        raise ValueError("Invalid geocoding response")
    results = body.get("results", [])
    if not isinstance(results, list):
        raise ValueError("Invalid geocoding results")
    return results


def _from_open_meteo(results: list[dict]) -> list[PlaceSuggestion]:
    places: list[PlaceSuggestion] = []
    for item in results:
        try:
            country = str(item.get("country_code") or "").upper()
            if not isinstance(item.get("name"), str) or len(country) != 2:
                continue
            places.append(suggestion(
                item["name"], item.get("admin1"), country, float(item["latitude"]), float(item["longitude"]),
                item.get("timezone"), item.get("country"),
            ))
        except (KeyError, TypeError, ValueError):
            continue  # an incomplete entry is skipped, never shown
    # Swiss places first; otherwise keep the relevance order of the API (stable sort).
    places.sort(key=lambda place: place.country != "CH")
    return places[:MAX_RESULTS]


def _simulated(query: str) -> list[PlaceSuggestion]:
    folded = _folded(query)
    places = []
    for key, aliases in PLACE_ALIASES.items():
        if any(_folded(alias).startswith(folded) for alias in aliases):
            name, canton, latitude, longitude, _ = PLACES[key]
            places.append(suggestion(name, canton, "CH", latitude, longitude, "Europe/Zurich", "Schweiz"))
    return places[:MAX_RESULTS]


_CACHE: dict[str, tuple[float, list[PlaceSuggestion]]] = {}


def _source(source: str) -> Literal["real", "simulated"]:
    if source in ("real", "simulated"):
        return source  # type: ignore[return-value]
    try:
        return "simulated" if load_settings().weather_provider == "simulated" else "real"
    except ValueError:
        return "real"


@places_router.get("/places/search", response_model=PlaceSearchResponse)
async def search_places(
    q: str = Query(min_length=2, max_length=60),
    source: Literal["real", "simulated", "default"] = "default",
) -> PlaceSearchResponse:
    """Suggestions for a typed place name (at least 2 characters, at most 6 results)."""
    query = " ".join(q.split())
    if len(query) < 2:
        raise HTTPException(status_code=422, detail={"code": "INVALID_PLACE", "params": {}})
    resolved = _source(source)
    if resolved == "simulated":
        return PlaceSearchResponse(query=query, source=resolved, results=_simulated(query))
    key = _folded(query)
    cached = _CACHE.get(key)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        return PlaceSearchResponse(query=query, source=resolved, results=cached[1])
    try:
        results = _from_open_meteo(await search_open_meteo(query))
    except Exception:
        logger.warning("Place search failed (geocoding unavailable)")
        raise HTTPException(status_code=503, detail={"code": "GEOCODING_UNAVAILABLE", "params": {}})
    if len(_CACHE) >= CACHE_SIZE:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = (time.monotonic(), results)
    return PlaceSearchResponse(query=query, source=resolved, results=results)
