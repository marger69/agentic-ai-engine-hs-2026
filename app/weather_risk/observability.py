"""Structured operational logging. Never log secrets, payloads or model free text."""

import structlog

logger = structlog.get_logger("weather_risk")


def log_event(event: str, **fields) -> None:
    """Log identifiers, statuses and counts only (see README: Observability)."""
    logger.info(event, **fields)
