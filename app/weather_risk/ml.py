"""Optional machine-learning adapter. The workflow runs fine without any model.

A model produces a structured prediction. Agents may *explain* it; they cannot change it
(the workflow rejects an agent output that reports a different label).
"""

import math
from typing import Protocol

from pydantic import BaseModel, Field

from app.weather_risk import workflow
from app.weather_risk.provider import Forecast, summarize_forecast

# Fixed feature order: a trained model must expect exactly these inputs.
FEATURE_NAMES = (
    "temperature_2m", "wind_speed_10m", "forecast_temperature_min", "forecast_temperature_max",
    "forecast_precipitation_sum", "forecast_gust_max",
)


class MLPrediction(BaseModel):
    model_name: str = Field(max_length=100)
    model_version: str = Field(max_length=50)
    label: str = Field(max_length=60)
    score: float | None = None


class WeatherRiskModel(Protocol):
    name: str
    version: str

    def predict(self, features: dict[str, float]) -> MLPrediction: ...


def prepare_features(weather: workflow.Weather, forecast: Forecast | None) -> dict[str, float]:
    """Numeric model input. Raises if data is missing: no silent imputation."""
    if forecast is None:
        raise ValueError("Forecast required for feature preparation")
    summary = summarize_forecast(forecast)
    values = {
        "temperature_2m": weather.current.temperature_2m,
        "wind_speed_10m": weather.current.wind_speed_10m,
        "forecast_temperature_min": summary.temperature_min_c,
        "forecast_temperature_max": summary.temperature_max_c,
        "forecast_precipitation_sum": summary.precipitation_sum_mm,
        "forecast_gust_max": summary.wind_gust_max_kmh,
    }
    if any(value is None or not math.isfinite(value) for value in values.values()):
        raise ValueError("Incomplete features")
    return {name: float(values[name]) for name in FEATURE_NAMES}  # type: ignore[arg-type]


class JoblibWeatherRiskModel:
    """Wraps a scikit-learn style classifier stored with joblib (e.g. model.joblib).

    Loading a joblib/pickle file can execute code: only load files you created yourself.
    """

    def __init__(self, path: str):
        import joblib  # imported lazily: the model is optional

        self._model = joblib.load(path)
        self.name = type(self._model).__name__
        self.version = "file"

    def predict(self, features: dict[str, float]) -> MLPrediction:
        row = [[features[name] for name in FEATURE_NAMES]]
        label = str(self._model.predict(row)[0])
        score = None
        if hasattr(self._model, "predict_proba"):
            score = round(float(max(self._model.predict_proba(row)[0])), 3)
        return MLPrediction(model_name=self.name, model_version=self.version, label=label, score=score)


def load_configured_model(path: str) -> WeatherRiskModel | None:
    """None if no model is configured; raises if a configured model cannot be loaded."""
    return JoblibWeatherRiskModel(path) if path else None
