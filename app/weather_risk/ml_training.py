"""Training data for the optional weather-risk model (variant A: labels from the app's own rules).

Each sample is one point in time at one Swiss place:

* features: exactly what ``ml.prepare_features`` computes at runtime (current values at hour t,
  24-hour summary of hours t .. t+23), so training and prediction use the same code path;
* label: the highest rule-based level of ``events.detect_events`` (LOW / MODERATE / HIGH / SEVERE).

The model therefore learns to reproduce the rules. It adds no knowledge beyond them; it shows
the ML path end to end (data → features → training → evaluation → versioned model → adapter).
Retrain whenever the rules in ``events.py`` or ``workflow.assess_indicators`` change.

No scikit-learn import here: the app can import this module without the ML dependencies.
"""

from dataclasses import dataclass
from datetime import datetime, timezone

from app.weather_risk import workflow
from app.weather_risk.common import max_level
from app.weather_risk.events import MAX_ELEVATION_FOR_GUST_RULE, detect_events
from app.weather_risk.ml import FEATURE_NAMES, prepare_features
from app.weather_risk.provider import Forecast

LABELS = ("LOW", "MODERATE", "HIGH", "SEVERE")
HOURLY_VARIABLES = ("temperature_2m", "wind_speed_10m", "precipitation", "wind_gusts_10m")
# One sample every 6 hours: enough data, and neighbouring samples overlap less.
SAMPLE_HOURS_UTC = (0, 6, 12, 18)
WINDOW_HOURS = 24


@dataclass(frozen=True)
class Place:
    name: str
    canton: str
    latitude: float
    longitude: float
    elevation_m: float


# Places up to 1000 m only: above that the gust rule is UNKNOWN, so the label would ignore storms.
TRAINING_PLACES = (
    Place("Zürich", "ZH", 47.377, 8.541, 408.0),
    Place("Bern", "BE", 46.948, 7.447, 549.0),
    Place("Basel", "BS", 47.559, 7.588, 260.0),
    Place("Genf", "GE", 46.204, 6.143, 375.0),
    Place("Lausanne", "VD", 46.520, 6.633, 495.0),
    Place("Neuenburg", "NE", 46.990, 6.929, 430.0),
    Place("Sitten", "VS", 46.233, 7.360, 491.0),
    Place("Lugano", "TI", 46.004, 8.951, 273.0),
    Place("Locarno", "TI", 46.170, 8.795, 205.0),
    Place("Luzern", "LU", 47.050, 8.309, 436.0),
    Place("Altdorf", "UR", 46.880, 8.644, 447.0),
    Place("St. Gallen", "SG", 47.424, 9.377, 670.0),
    Place("Chur", "GR", 46.850, 9.532, 593.0),
    Place("Schaffhausen", "SH", 47.696, 8.634, 403.0),
)
assert all(place.elevation_m <= MAX_ELEVATION_FOR_GUST_RULE for place in TRAINING_PLACES)


@dataclass(frozen=True)
class Sample:
    place: str
    time: int  # unix seconds (UTC) of the "current" hour
    features: dict[str, float]
    label: str

    def row(self) -> list[float]:
        return [self.features[name] for name in FEATURE_NAMES]


def rule_label(weather: workflow.Weather, forecast: Forecast) -> str:
    """The label the model learns: the highest level of the app's rule-based events."""
    return max_level([event.level for event in detect_events(weather, forecast)])


def _number(value) -> float | None:
    return None if value is None else float(value)


def _weather(place: Place, time: int, temperature: float, wind: float, source: str) -> workflow.Weather:
    return workflow.Weather(
        status="ok", source=source, source_url="https://open-meteo.com/",
        data_type="modelled current conditions",
        location=workflow.Location(
            name=place.name, canton=place.canton, country="CH",
            latitude=place.latitude, longitude=place.longitude, elevation_m=place.elevation_m,
        ),
        timezone="Europe/Zurich",
        current=workflow.Current(
            time=datetime.fromtimestamp(time, timezone.utc).isoformat(timespec="minutes"),
            temperature_2m=temperature, wind_speed_10m=wind,
        ),
        units=workflow.Units(temperature_2m="°C", wind_speed_10m="km/h"),
    )


def samples_from_hourly(place: Place, hourly: dict, source: str = "Open-Meteo Historical Weather API") -> list[Sample]:
    """Turn one hourly series (Open-Meteo ``hourly`` block, unixtime) into labelled samples.

    A window with a missing value is skipped: no silent imputation, as at runtime.
    """
    times = [int(t) for t in hourly["time"]]
    series = {name: [_number(v) for v in hourly[name]] for name in HOURLY_VARIABLES}
    samples: list[Sample] = []
    for i in range(len(times) - WINDOW_HOURS + 1):
        start = times[i]
        if start % 3600 or (start // 3600) % 24 not in SAMPLE_HOURS_UTC:
            continue
        window = slice(i, i + WINDOW_HOURS)
        temperature, wind = series["temperature_2m"][i], series["wind_speed_10m"][i]
        if temperature is None or wind is None or wind < 0:
            continue
        # A gap in the window would make the gust rule UNKNOWN and the label too low.
        if any(value is None for name in HOURLY_VARIABLES[2:] + ("temperature_2m",) for value in series[name][window]):
            continue
        try:
            forecast = Forecast.model_validate({
                "status": "ok", "source": source, "data_type": "modelled hourly forecast",
                "hourly": {
                    "time": times[window],
                    "temperature_2m": series["temperature_2m"][window],
                    "precipitation": series["precipitation"][window],
                    "wind_gusts_10m": series["wind_gusts_10m"][window],
                },
                "units": {"time": "unixtime", "temperature_2m": "°C", "precipitation": "mm", "wind_gusts_10m": "km/h"},
            })
            weather = _weather(place, start, temperature, wind, source)
            features = prepare_features(weather, forecast)
        except ValueError:  # gaps, non-contiguous hours or incomplete features (ValidationError included)
            continue
        label = rule_label(weather, forecast)
        if label not in LABELS:
            continue
        samples.append(Sample(place=place.name, time=start, features=features, label=label))
    return samples
