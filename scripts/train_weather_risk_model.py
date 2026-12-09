"""Train the optional weather-risk ML model (variant A: labels from the app's own rules).

    .venv\\Scripts\\python.exe scripts\\train_weather_risk_model.py

Steps:
1. Download hourly historical weather (Open-Meteo Historical Weather API, free for
   non-commercial use, no key) for the Swiss places in ``ml_training.TRAINING_PLACES``.
   Responses are cached under ``data/weather_risk_training/`` (git-ignored).
2. Build samples with ``ml_training.samples_from_hourly``: same features as at runtime,
   label = highest rule-based level.
3. Time split: train before ``--test-from``, test from then on (no future data in training).
4. Train a scikit-learn ``HistGradientBoostingClassifier`` (balanced class weights: HIGH and
   SEVERE are rare), evaluate it against the test years and the rules, and write:
   ``models/weather_risk/model.joblib`` and the model card ``model.json`` next to it.

Then set ``WEATHER_RISK_ML_MODEL_PATH=models/weather_risk/model.joblib`` in ``.env``.

The model only learns to reproduce the rules; it is a demonstration of the ML path, not a
better risk assessment. Historical data is reanalysis (ERA5), not a stored forecast.
"""

import argparse
import json
import sys
import time
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.weather_risk.ml import FEATURE_NAMES  # noqa: E402
from app.weather_risk.ml_training import (  # noqa: E402
    HOURLY_VARIABLES, LABELS, SAMPLE_HOURS_UTC, TRAINING_PLACES, Place, Sample, samples_from_hourly,
)

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
MODEL_NAME = "weather-risk-rules-gbt"


def download(place: Place, start: date, end: date, cache: Path) -> dict:
    """Hourly series of one place (cached). One request per place."""
    file = cache / f"{place.name.replace(' ', '_').replace('.', '')}_{start}_{end}.json"
    if file.exists():
        return json.loads(file.read_text(encoding="utf-8"))
    params = {
        "latitude": place.latitude, "longitude": place.longitude,
        "start_date": start.isoformat(), "end_date": end.isoformat(),
        "hourly": ",".join(HOURLY_VARIABLES), "wind_speed_unit": "kmh",
        "timezone": "GMT", "timeformat": "unixtime",
    }
    # A 10-year request counts as ~100 calls; the free API allows ~600 per minute: wait on 429.
    for attempt in range(5):
        response = httpx.get(ARCHIVE_URL, params=params, headers={"User-Agent": "weather-risk-training-script"}, timeout=120.0)
        if response.status_code != 429:
            break
        print("  Open-Meteo-Limit erreicht, warte 65 s …", flush=True)
        time.sleep(65)
    response.raise_for_status()
    hourly = response.json()["hourly"]
    cache.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(hourly), encoding="utf-8")
    time.sleep(1.0)  # be polite to the free API
    return hourly


def counts(samples: list[Sample]) -> dict[str, int]:
    found = Counter(sample.label for sample in samples)
    return {label: found.get(label, 0) for label in LABELS}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2015, 1, 1))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2024, 12, 31))
    parser.add_argument("--test-from", type=date.fromisoformat, default=date(2023, 1, 1))
    parser.add_argument("--out", type=Path, default=ROOT / "models" / "weather_risk")
    parser.add_argument("--cache", type=Path, default=ROOT / "data" / "weather_risk_training")
    args = parser.parse_args()

    import joblib
    import numpy as np
    import sklearn
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.metrics import accuracy_score, balanced_accuracy_score, classification_report, confusion_matrix

    samples: list[Sample] = []
    for place in TRAINING_PLACES:
        print(f"Daten: {place.name} ({place.canton}) …", flush=True)
        samples += samples_from_hourly(place, download(place, args.start, args.end, args.cache))
    split = int(datetime.combine(args.test_from, datetime.min.time(), timezone.utc).timestamp())
    train = [s for s in samples if s.time < split]
    test = [s for s in samples if s.time >= split]
    if not train or not test:
        print("Zu wenig Daten für Training und Test.", file=sys.stderr)
        return 1
    print(f"Samples: {len(samples)} (Training {len(train)}, Test {len(test)})")
    print(f"Labels Training: {counts(train)}")
    print(f"Labels Test:     {counts(test)}")

    x_train = np.array([s.row() for s in train])
    y_train = np.array([s.label for s in train])
    x_test = np.array([s.row() for s in test])
    y_test = np.array([s.label for s in test])

    model = HistGradientBoostingClassifier(class_weight="balanced", random_state=0)
    model.fit(x_train, y_train)
    predicted = model.predict(x_test)

    present = [label for label in LABELS if label in set(y_train) | set(y_test)]
    report = classification_report(y_test, predicted, labels=present, output_dict=True, zero_division=0)
    metrics = {
        "agreement_with_rules_accuracy": round(float(accuracy_score(y_test, predicted)), 4),
        "balanced_accuracy": round(float(balanced_accuracy_score(y_test, predicted)), 4),
        "baseline_always_low_accuracy": round(float(np.mean(y_test == "LOW")), 4),
        "per_class": {
            label: {key: round(float(report[label][key]), 4) for key in ("precision", "recall", "f1-score", "support")}
            for label in present
        },
        "confusion_matrix": {"labels": present, "rows_true_cols_predicted": confusion_matrix(y_test, predicted, labels=present).tolist()},
    }
    print(classification_report(y_test, predicted, labels=present, zero_division=0))

    created = datetime.now(timezone.utc)
    card = {
        "model_name": MODEL_NAME,
        "model_version": created.strftime("%Y.%m.%d"),
        "created_utc": created.isoformat(timespec="seconds"),
        "variant": "A: labels from the app's own rules (the model reproduces the rules)",
        "estimator": type(model).__name__,
        "estimator_params": {"class_weight": "balanced", "random_state": 0},
        "scikit_learn_version": sklearn.__version__,
        "feature_names": list(FEATURE_NAMES),
        "labels": present,
        "label_definition": "max level of events.detect_events (HEAT, FROST, STORM) for the given weather and 24-hour window",
        "data": {
            "source": "Open-Meteo Historical Weather API (reanalysis, e.g. ERA5), https://open-meteo.com/",
            "license": "CC BY 4.0, free for non-commercial use",
            "places": [p.name for p in TRAINING_PLACES],
            "max_elevation_m": max(p.elevation_m for p in TRAINING_PLACES),
            "period": [args.start.isoformat(), args.end.isoformat()],
            "sample_hours_utc": list(SAMPLE_HOURS_UTC),
            "train_until_exclusive": args.test_from.isoformat(),
            "train_counts": counts(train),
            "test_counts": counts(test),
        },
        "metrics_test": metrics,
        "limitations": [
            "Learns only the illustrative/indicative rules of this demonstrator; no real damage or warning data.",
            "Valid for places up to 1000 m: above that the gust rule is UNKNOWN, the model does not know this.",
            "Trained on reanalysis, applied to forecasts: the data sources differ.",
            "HAIL, HEAVY_RAIN, SNOW, FLOOD etc. have no rule and are therefore not learned.",
            "The prediction never changes the rule-based level; agents may only explain it.",
        ],
    }
    args.out.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, args.out / "model.joblib")
    (args.out / "model.json").write_text(json.dumps(card, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Modell: {args.out / 'model.joblib'}")
    print(f"Model Card: {args.out / 'model.json'}")
    print(f"Übereinstimmung mit den Regeln (Test): {metrics['agreement_with_rules_accuracy']:.2%}, "
          f"balanced accuracy {metrics['balanced_accuracy']:.2%}, Baseline immer LOW {metrics['baseline_always_low_accuracy']:.2%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
