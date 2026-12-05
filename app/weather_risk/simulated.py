"""Deterministic SIMULATED weather data for demos and tests. Never real measurements."""

import time
import unicodedata
from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo

SIMULATED_SOURCE = "SIMULATED DATA"

# scenario -> (temperature °C, sustained wind km/h, hourly gust km/h, description)
SCENARIOS: dict[str, tuple[float, float, float, str]] = {
    "calm": (12.0, 8.0, 20.0, "Ruhiges Wetter: kein relevantes Ereignis"),
    "heat_moderate": (31.0, 10.0, 25.0, "Hitze, mittlere Stufe der Demo-Regel"),
    "heat_high": (36.0, 10.0, 25.0, "Starke Hitze nach Demo-Regel"),
    "winter_storm": (-2.0, 20.0, 95.0, "Frost und Sturmböen gleichzeitig (zwei Ereignisse)"),
    "storm_severe": (8.0, 30.0, 118.0, "Sehr starke Böen in der Prognose"),
}

# Known simulated places: name -> (canton, latitude, longitude, elevation in m)
PLACES = {
    "bern": ("Bern", "Bern", 46.948, 7.447, 549.0),
    "zurich": ("Zürich", "Zürich", 47.377, 8.541, 408.0),
    "davos": ("Davos", "Graubünden", 46.802, 9.836, 1560.0),
    "genf": ("Genf", "Genève", 46.204, 6.143, 375.0),
}
# Names of the simulated places in de / en / fr / ja (the real provider relies on Open-Meteo
# geocoding, which knows many exonyms). Compared after case and accent folding.
PLACE_ALIASES = {
    "bern": ("Bern", "Berne", "ベルン"),
    "zurich": ("Zürich", "Zurich", "Zuerich", "Zurigo", "チューリッヒ", "チューリヒ"),
    "davos": ("Davos", "ダボス"),
    "genf": ("Genf", "Geneva", "Genève", "Geneve", "Ginevra", "ジュネーブ", "ジュネーヴ"),
}


def _normalized(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in folded if not unicodedata.combining(char)).strip()


def resolve_place(place: str) -> str | None:
    """Key of a simulated place for any of its names, or None if unknown."""
    key = _normalized(place.split(",", 1)[0])
    for name, aliases in PLACE_ALIASES.items():
        if key in {_normalized(alias) for alias in aliases}:
            return name
    return None


class SimulatedWeatherProvider:
    name = "Simulated test data"
    origin: Literal["REAL", "SIMULATED"] = "SIMULATED"

    def __init__(self, scenario: str = "calm"):
        if scenario not in SCENARIOS:
            raise ValueError(f"Unknown simulation scenario '{scenario}'")
        self.scenario = scenario

    async def get_current_weather(self, place: str, latitude: float | None = None, longitude: float | None = None) -> dict:
        key = resolve_place(place)
        if key is None:
            return {
                "status": "error", "code": "place_not_found",
                "message": f"Simulierte Daten gibt es nur für: {', '.join(p[0] for p in PLACES.values())}.",
            }
        name, canton, latitude, longitude, elevation = PLACES[key]
        temperature, wind, _, _ = SCENARIOS[self.scenario]
        return {
            "status": "ok", "source": SIMULATED_SOURCE, "source_url": "https://example.invalid/simulated",
            "data_type": "simulated current conditions", "simulated": True,
            "timezone": "Europe/Zurich",
            "location": {
                "name": name, "canton": canton, "country": "CH", "latitude": latitude,
                "longitude": longitude, "elevation_m": elevation,
            },
            "current": {
                "time": datetime.now(ZoneInfo("Europe/Zurich")).isoformat(timespec="minutes"),
                "temperature_2m": temperature, "wind_speed_10m": wind,
            },
            "units": {"temperature_2m": "°C", "wind_speed_10m": "km/h"},
        }

    async def get_forecast(self, latitude: float, longitude: float) -> dict:
        temperature, _, gust, _ = SCENARIOS[self.scenario]
        start = int(time.time()) // 3600 * 3600
        return {
            "status": "ok", "source": SIMULATED_SOURCE, "data_type": "simulated hourly forecast",
            "simulated": True,
            "hourly": {
                "time": [start + hour * 3600 for hour in range(24)],
                "temperature_2m": [temperature] * 24,
                "precipitation": [0.0] * 24,
                "wind_gusts_10m": [gust] * 24,
            },
            "units": {"time": "unixtime", "temperature_2m": "°C", "precipitation": "mm", "wind_gusts_10m": "km/h"},
        }

    async def get_historical_weather(self, latitude: float, longitude: float, day: date) -> dict:
        return {
            "status": "error", "code": "not_supported",
            "message": "Historische Daten werden nicht simuliert.",
        }
