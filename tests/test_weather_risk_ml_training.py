"""Training data and model card of the optional weather-risk model (no network)."""

import json

import pytest

from app.weather_risk import ml
from app.weather_risk.ml_training import TRAINING_PLACES, samples_from_hourly

PLACE = TRAINING_PLACES[0]  # Zürich, 408 m
START = 1_700_006_400  # 2023-11-15 00:00 UTC


def hourly(hours=48, temperature=10.0, wind=10.0, rain=0.0, gust=20.0, **overrides):
    data = {
        "time": [START + 3600 * i for i in range(hours)],
        "temperature_2m": [temperature] * hours,
        "wind_speed_10m": [wind] * hours,
        "precipitation": [rain] * hours,
        "wind_gusts_10m": [gust] * hours,
    }
    for name, (index, value) in overrides.items():
        data[name][index] = value
    return data


def test_samples_only_at_sample_hours_with_full_window():
    samples = samples_from_hourly(PLACE, hourly(48))
    # 48 hours, 24-hour window: start hours 0..24 → 0, 6, 12, 18, 24
    assert [(s.time - START) // 3600 for s in samples] == [0, 6, 12, 18, 24]
    assert all(s.label == "LOW" for s in samples)
    assert set(samples[0].features) == set(ml.FEATURE_NAMES)


@pytest.mark.parametrize(
    ("kwargs", "label"),
    [
        ({"temperature": 31.0}, "MODERATE"),
        ({"temperature": 36.0}, "HIGH"),
        ({"temperature": -12.0}, "HIGH"),
        ({"wind": 45.0, "gust": 50.0}, "MODERATE"),
        ({"gust": 95.0}, "HIGH"),
        ({"gust": 115.0}, "SEVERE"),
    ],
)
def test_label_is_the_rule_based_level(kwargs, label):
    assert samples_from_hourly(PLACE, hourly(24, **kwargs))[0].label == label


def test_window_with_a_gap_is_skipped():
    assert samples_from_hourly(PLACE, hourly(24, wind_gusts_10m=(5, None))) == []
    assert samples_from_hourly(PLACE, hourly(24, precipitation=(23, None))) == []


def test_training_places_stay_below_the_gust_rule_limit():
    assert all(place.elevation_m <= 1000 for place in TRAINING_PLACES)


def test_model_card_sets_name_version_and_checks_features(tmp_path):
    joblib = pytest.importorskip("joblib")
    tree = pytest.importorskip("sklearn.tree")
    rows = [s.row() for s in samples_from_hourly(PLACE, hourly(24))]
    rows += [s.row() for s in samples_from_hourly(PLACE, hourly(24, gust=115.0))]
    model = tree.DecisionTreeClassifier().fit(rows, ["LOW", "SEVERE"])
    path = tmp_path / "model.joblib"
    joblib.dump(model, path)
    card = {"model_name": "weather-risk-rules-gbt", "model_version": "2026.12.09", "feature_names": list(ml.FEATURE_NAMES)}
    (tmp_path / "model.json").write_text(json.dumps(card), encoding="utf-8")

    loaded = ml.load_configured_model(str(path))
    prediction = loaded.predict(samples_from_hourly(PLACE, hourly(24, gust=115.0))[0].features)
    assert (prediction.model_name, prediction.model_version, prediction.label) == ("weather-risk-rules-gbt", "2026.12.09", "SEVERE")

    card["feature_names"] = ["temperature_2m"]
    (tmp_path / "model.json").write_text(json.dumps(card), encoding="utf-8")
    with pytest.raises(ValueError):
        ml.load_configured_model(str(path))
