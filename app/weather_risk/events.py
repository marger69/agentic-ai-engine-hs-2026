"""Rule-based detection of weather events from structured weather data (no AI involved)."""

import math
from typing import Literal

from pydantic import BaseModel

from app.weather_risk import workflow
from app.weather_risk.common import EVALUATED_EVENTS, UNEVALUATED_EVENTS, Level, max_level
from app.weather_risk.provider import Forecast

WIND_SOURCE = "https://www.meteoswiss.admin.ch/weather/hazards/explanation-of-the-danger-levels/wind.html"
ILLUSTRATIVE = "Illustrative Demo-Regel (nicht fachlich validiert)"
# Orte bis zu dieser Höhe: MeteoSchweiz-Schwellen für tiefe und mittlere Lagen gelten überall.
MAX_ELEVATION_FOR_GUST_RULE = 1000


class Indicator(BaseModel):
    name: str
    event_type: str
    level: Level
    value: float | None = None
    unit: str
    rule: str
    basis: str
    rule_origin: Literal["ILLUSTRATIVE", "METEOSWISS_INDICATIVE"]


class HazardEvent(BaseModel):
    """One weather event with all indicators that contribute to it."""

    event_type: str
    level: Level
    indicators: list[Indicator]


def gust_indicator(forecast: Forecast | None, elevation: float | None) -> Indicator:
    rule = (
        "Indikativer Vergleich für Orte <= 1000 m (MeteoSchweiz, tiefe/mittlere Lagen): "
        "<70 km/h LOW, >=70 MODERATE, >=90 HIGH, >=110 SEVERE; keine offizielle Warnung."
    )
    unknown = Indicator(
        name="FORECAST_GUST", event_type="STORM", level="UNKNOWN", unit="km/h",
        rule="Nicht bewertbar: vollständige Böenprognose und Ortshöhe <= 1000 m erforderlich.",
        basis=WIND_SOURCE, rule_origin="METEOSWISS_INDICATIVE",
    )
    if (
        forecast is None or isinstance(elevation, bool)
        or not isinstance(elevation, (int, float)) or not math.isfinite(elevation)
        or elevation < 0 or elevation > MAX_ELEVATION_FOR_GUST_RULE
        or any(value is None for value in forecast.hourly.wind_gusts_10m)
    ):
        return unknown
    gust = max(value for value in forecast.hourly.wind_gusts_10m if value is not None)
    level: Level = "SEVERE" if gust >= 110 else "HIGH" if gust >= 90 else "MODERATE" if gust >= 70 else "LOW"
    return Indicator(
        name="FORECAST_GUST", event_type="STORM", level=level, value=gust, unit="km/h",
        rule=rule, basis=WIND_SOURCE, rule_origin="METEOSWISS_INDICATIVE",
    )


def detect_events(weather: workflow.Weather, forecast: Forecast | None) -> list[HazardEvent]:
    """Group all indicators by event; the event level is the highest known indicator level."""
    indicators: list[Indicator] = []
    event_of = {"HEAT": "HEAT", "FROST": "FROST", "WIND": "STORM"}
    names = {"HEAT": "TEMPERATURE_HEAT", "FROST": "TEMPERATURE_FROST", "WIND": "SUSTAINED_WIND"}
    for risk in workflow.assess_indicators(weather):
        indicators.append(Indicator(
            name=names[risk.event], event_type=event_of[risk.event], level=risk.level,
            value=risk.value, unit=risk.unit, rule=risk.rule, basis=ILLUSTRATIVE,
            rule_origin="ILLUSTRATIVE",
        ))
    indicators.append(gust_indicator(forecast, weather.location.elevation_m))
    return [
        HazardEvent(
            event_type=event,
            level=max_level([item.level for item in indicators if item.event_type == event]),
            indicators=[item for item in indicators if item.event_type == event],
        )
        for event in EVALUATED_EVENTS
    ]


def unevaluated_events() -> list[str]:
    """Events without a validated rule or data: reported as UNKNOWN, never guessed."""
    return list(UNEVALUATED_EVENTS)
