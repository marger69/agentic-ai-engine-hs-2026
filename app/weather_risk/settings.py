"""Operational settings, read from environment variables (never from source code)."""

import os
from dataclasses import dataclass

PROVIDERS = ("mcp", "simulated")


@dataclass(frozen=True)
class Settings:
    # Retries after the first attempt, per provider/agent call. Always bounded.
    max_retries: int = 1
    provider_timeout_seconds: float = 30.0
    agent_timeout_seconds: float = 25.0
    workflow_timeout_seconds: float = 240.0
    # 0 information only, 1 analysis, 2 AI proposes measures and a human decides.
    automation_level: int = 2
    weather_provider: str = "mcp"
    ml_model_path: str = ""
    human_approval_min_level: str = "HIGH"
    # Conservative assumption: recommendations at or above the minimum level can affect customers.
    recommendations_affect_customers: bool = True
    # How often a person may request a reanalysis of the same request (chain length).
    max_reanalyses: int = 2

    @property
    def max_attempts(self) -> int:
        return self.max_retries + 1


def _number(name: str, default, low, high, cast):
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = cast(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number") from exc
    if not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}")
    return value


def load_settings() -> Settings:
    """Read and validate all settings; invalid values fail loudly instead of being ignored."""
    provider = os.getenv("WEATHER_PROVIDER", "mcp").strip().lower() or "mcp"
    if provider not in PROVIDERS:
        raise ValueError(f"WEATHER_PROVIDER must be one of {PROVIDERS}")
    min_level = os.getenv("WEATHER_RISK_APPROVAL_MIN_LEVEL", "HIGH").strip().upper() or "HIGH"
    if min_level not in ("MODERATE", "HIGH", "SEVERE"):
        raise ValueError("WEATHER_RISK_APPROVAL_MIN_LEVEL must be MODERATE, HIGH or SEVERE")
    affects = os.getenv("WEATHER_RISK_RECOMMENDATIONS_AFFECT_CUSTOMERS", "true").strip().lower()
    if affects not in ("true", "false"):
        raise ValueError("WEATHER_RISK_RECOMMENDATIONS_AFFECT_CUSTOMERS must be true or false")
    automation = _number("WEATHER_RISK_AUTOMATION_LEVEL", 2, 0, 3, int)
    if automation == 3:
        raise ValueError("Automation level 3 (autonomous actions) is intentionally not implemented")
    return Settings(
        max_retries=_number("WEATHER_RISK_MAX_RETRIES", 1, 0, 3, int),
        provider_timeout_seconds=_number("WEATHER_RISK_PROVIDER_TIMEOUT_SECONDS", 30.0, 1, 120, float),
        agent_timeout_seconds=_number("WEATHER_RISK_AGENT_TIMEOUT_SECONDS", 25.0, 1, 120, float),
        workflow_timeout_seconds=_number("WEATHER_RISK_WORKFLOW_TIMEOUT_SECONDS", 240.0, 5, 280, float),
        automation_level=automation,
        weather_provider=provider,
        ml_model_path=os.getenv("WEATHER_RISK_ML_MODEL_PATH", "").strip(),
        human_approval_min_level=min_level,
        recommendations_affect_customers=affects == "true",
        max_reanalyses=_number("WEATHER_RISK_MAX_REANALYSES", 2, 0, 5, int),
    )
