"""Replaceable weather providers: the interface, the MCP-backed real provider and a factory."""

from datetime import date, datetime, timezone
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.weather_risk import workflow


class HourlyForecast(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False)

    time: list[int] = Field(min_length=24, max_length=24)
    temperature_2m: list[float | None] = Field(min_length=24, max_length=24)
    precipitation: list[float | None] = Field(min_length=24, max_length=24)
    wind_gusts_10m: list[float | None] = Field(min_length=24, max_length=24)

    @model_validator(mode="after")
    def valid_hours(self):
        if any(b - a != 3600 for a, b in zip(self.time, self.time[1:])):
            raise ValueError("Forecast hours are not contiguous")
        if any(value is not None and value < 0 for value in self.precipitation + self.wind_gusts_10m):
            raise ValueError("Negative precipitation or wind gust")
        return self


class ForecastUnits(BaseModel):
    time: Literal["unixtime"]
    temperature_2m: Literal["°C"]
    precipitation: Literal["mm"]
    wind_gusts_10m: Literal["km/h"]


class Forecast(BaseModel):
    status: Literal["ok"]
    source: str
    data_type: Literal["modelled hourly forecast", "simulated hourly forecast"]
    simulated: bool = False
    hourly: HourlyForecast
    units: ForecastUnits

    @model_validator(mode="after")
    def simulated_flag_matches_type(self):
        if self.simulated != self.data_type.startswith("simulated"):
            raise ValueError("Simulated flag and data type are inconsistent")
        return self


class ForecastSummary(BaseModel):
    """Aggregates computed by code, so that agents never have to read raw hourly arrays."""

    window_start_utc: str
    window_end_utc: str
    hours: int
    temperature_min_c: float | None
    temperature_max_c: float | None
    precipitation_sum_mm: float | None
    wind_gust_max_kmh: float | None
    missing_values: int


def ensure_forecast_is_current(forecast: Forecast) -> None:
    """Freshness is a data-quality check at fetch time, not a property of a stored forecast."""
    if not 0 <= datetime.now(timezone.utc).timestamp() - forecast.hourly.time[0] < 3600:
        raise ValueError("Forecast does not start in the current UTC hour")


def summarize_forecast(forecast: Forecast) -> ForecastSummary:
    hourly = forecast.hourly

    def known(values):
        return [value for value in values if value is not None]

    temperature, rain, gusts = (
        known(hourly.temperature_2m), known(hourly.precipitation), known(hourly.wind_gusts_10m)
    )
    return ForecastSummary(
        window_start_utc=datetime.fromtimestamp(hourly.time[0], timezone.utc).isoformat(timespec="minutes"),
        window_end_utc=datetime.fromtimestamp(hourly.time[-1] + 3600, timezone.utc).isoformat(timespec="minutes"),
        hours=len(hourly.time),
        temperature_min_c=min(temperature) if temperature else None,
        temperature_max_c=max(temperature) if temperature else None,
        precipitation_sum_mm=round(sum(rain), 1) if len(rain) == 24 else None,
        wind_gust_max_kmh=max(gusts) if gusts else None,
        missing_values=72 - len(temperature) - len(rain) - len(gusts),
    )


class WeatherProvider(Protocol):
    """Interface every weather source implements; the workflow depends only on this."""

    name: str
    origin: Literal["REAL", "SIMULATED"]

    async def get_current_weather(
        self, place: str, latitude: float | None = None, longitude: float | None = None,
    ) -> dict: ...
    async def get_forecast(self, latitude: float, longitude: float) -> dict: ...
    async def get_historical_weather(self, latitude: float, longitude: float, day: date) -> dict: ...


class McpWeatherProvider:
    """Real Open-Meteo data, reached through the project's weather MCP server."""

    name = "Open-Meteo via MCP"
    origin: Literal["REAL", "SIMULATED"] = "REAL"

    async def get_current_weather(
        self, place: str, latitude: float | None = None, longitude: float | None = None,
    ) -> dict:
        return await workflow.fetch_weather(place, latitude, longitude)

    async def get_forecast(self, latitude: float, longitude: float) -> dict:
        return await workflow.call_weather_tool(
            "get_hourly_weather_forecast", {"latitude": latitude, "longitude": longitude}
        )

    async def get_historical_weather(self, latitude: float, longitude: float, day: date) -> dict:
        # Part of the interface; no historical MCP tool exists yet, so the result stays UNKNOWN.
        return {
            "status": "error", "code": "not_supported",
            "message": "Historische Wetterdaten sind in diesem Prototyp nicht angebunden.",
        }


def create_provider(name: str, scenario: str = "calm") -> WeatherProvider:
    if name == "mcp":
        return McpWeatherProvider()
    if name == "simulated":
        from app.weather_risk.simulated import SimulatedWeatherProvider

        return SimulatedWeatherProvider(scenario)
    raise ValueError(f"Unknown weather provider '{name}'")
