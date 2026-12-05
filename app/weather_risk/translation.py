"""Display translation of agent texts (chat message category B) – a separate, bounded step.

Chat messages fall into three categories:

* A – system and flow messages (code): sent as message codes with parameters and translated
  in the browser from the language files. Never translated by an LLM.
* B – agent results (LLM free text): written in the run's ``output_language``. For another
  UI language they can be translated here, on request, for display only.
* C – user input (place, approval comment): never translated.

A translation is NOT a workflow run: risk level, routing, gates and the human decision are
not recomputed and the original agent texts in the state are never changed. The original
stays authoritative; translations are cached per workflow and target language in the state
(``state.translations``) and every translation attempt is recorded in the audit trail.

All agent texts of a workflow are translated in ONE bundled call. Afterwards the result is
checked: the same keys, the same numbers and the same codes as the original. A translation
that fails the check is discarded and the original is shown.
"""

from __future__ import annotations

import asyncio
import os
import re
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Literal

from pydantic import BaseModel, Field

from app import config
from app.weather_risk.chat_events import replay
from app.weather_risk.observability import log_event
from app.weather_risk.settings import _number
from app.weather_risk.state import TranslationRecord, WeatherRiskWorkflowState

LANGUAGE_NAMES = {"de": "Deutsch", "en": "Englisch", "fr": "Französisch", "ja": "Japanisch (です/ます-Form)"}
MAX_SEGMENTS = 120

TranslationStatus = Literal["ORIGINAL", "TRANSLATED", "REJECTED", "UNAVAILABLE", "DISABLED"]


# ---- configuration ------------------------------------------------------------------------


@dataclass(frozen=True)
class TranslationSettings:
    enabled: bool = True
    # A small, fast model is enough for translating short texts.
    model: str = ""
    timeout_seconds: float = 20.0
    max_retries: int = 1


def load_translation_settings() -> TranslationSettings:
    enabled = os.getenv("CHAT_TRANSLATION_ENABLED", "true").strip().lower()
    if enabled not in ("true", "false"):
        raise ValueError("CHAT_TRANSLATION_ENABLED must be true or false")
    return TranslationSettings(
        enabled=enabled == "true",
        model=os.getenv("CHAT_TRANSLATION_MODEL", "").strip() or config.DEFAULT_LLM_MODEL,
        timeout_seconds=_number("CHAT_TRANSLATION_TIMEOUT_SECONDS", 20.0, 1, 120, float),
        max_retries=_number("CHAT_TRANSLATION_MAX_RETRIES", 1, 0, 3, int),
    )


# ---- which texts are translated (the same keys the browser uses) ----------------------------


def agent_texts(state: WeatherRiskWorkflowState, max_reanalyses: int) -> dict[str, str]:
    """All agent free texts (category B) the chat shows for this workflow, by stable key.

    Derived from the same events the chat displays: completed AI agent steps (short text,
    evidence, unknowns, reasoning text) and the result (summary, measures, insurance, claims,
    governance, unknowns). Code steps and a code-fallback summary are not agent texts and
    are not translated.
    """
    texts: dict[str, str] = {}
    steps, finished = {}, None
    for event in replay(state, max_reanalyses):
        if event.event == "STEP_STATUS_CHANGED" and event.step_type == "AI AGENT":
            steps[event.step_id] = event
        if event.event == "WORKFLOW_FINISHED":
            finished = event.outcome
    for step_id, event in steps.items():
        if event.status != "COMPLETED":
            continue
        if event.text:
            texts[f"step.{step_id}.text"] = event.text
        if event.result:
            for name in ("evidence", "unknowns"):
                for index, item in enumerate(getattr(event.result, name)):
                    texts[f"step.{step_id}.{name}.{index}"] = item
            if event.result.reasoning is None and event.result.reasoning_text:
                texts[f"step.{step_id}.reasoning_text"] = event.result.reasoning_text
    if finished is not None:
        if finished.summary and finished.summary_source == "AGENT":
            texts["outcome.summary"] = finished.summary
        if finished.claims_summary:
            texts["outcome.claims_summary"] = finished.claims_summary
        for name in ("measures", "insurance_relevance", "governance_findings", "unknowns"):
            for index, item in enumerate(getattr(finished, name)):
                texts[f"outcome.{name}.{index}"] = item
    return {key: value for key, value in texts.items() if value.strip()}


# ---- checks after the translation ------------------------------------------------------------

_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
# Codes: UPPER_CASE / UPPERCASE words (≥ 3 letters) and snake_case identifiers. ASCII
# lookarounds instead of \b, because Japanese characters count as word characters.
_CODE = re.compile(
    r"(?<![A-Za-z0-9_])(?:[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+|[A-Z]{3,}|[a-z][a-z0-9]*(?:_[a-z0-9]+)+)(?![A-Za-z0-9_])"
)


def _numbers(text: str) -> Counter:
    normalized = unicodedata.normalize("NFKC", text)
    return Counter(re.sub(r"[.,]", "", match) for match in _NUMBER.findall(normalized))


def _codes(text: str) -> Counter:
    return Counter(_CODE.findall(unicodedata.normalize("NFKC", text)))


def check_translation(original: dict[str, str], translated: dict[str, str]) -> list[str]:
    """Problems of a translation (empty list = accepted). Codes only, no free text."""
    problems: list[str] = []
    if set(translated) != set(original):
        problems.append("KEYS_CHANGED")
    for key, source in original.items():
        target = translated.get(key)
        if target is None:
            continue
        if not target.strip():
            problems.append("EMPTY_TEXT")
        elif len(target) > 3 * len(source) + 80:
            problems.append("TEXT_TOO_LONG")
        if _numbers(target) != _numbers(source):
            problems.append("NUMBERS_CHANGED")
        if _codes(target) != _codes(source):
            problems.append("CODES_CHANGED")
    return sorted(set(problems))


# ---- the translator (LLM) --------------------------------------------------------------------


class TranslationItem(BaseModel):
    key: str = Field(max_length=80)
    text: str = Field(max_length=20000)


class TranslationOutput(BaseModel):
    items: list[TranslationItem] = Field(max_length=MAX_SEGMENTS)


_INSTRUCTION = (
    "Du bist ein Übersetzer für Texte eines Wetterrisiko-Demonstrators. Die Eingabe ist JSON mit "
    "source_language, target_language und items (key, text). Übersetze jeden text aus "
    "source_language in target_language und gib jedes item mit demselben key genau einmal zurück. "
    "Regeln: Übersetze nur Freitext. Lass Codes (Wörter in GROSSBUCHSTABEN oder mit Unterstrich, z. B. "
    "HIGH, SEVERE, STORM, building_impact), Zahlen, Einheiten, Ortsnamen und Agent-Namen (z. B. "
    "Weather Data Analyst) unverändert. Füge nichts hinzu, lass nichts weg, schwäche nichts ab und "
    "verstärke nichts: Bewertungen, Unsicherheiten und Verneinungen bleiben genau gleich. Japanisch "
    "in sachlicher です/ます-Form. Markdown-Formatierung (Überschriften, Listen, **fett**, `Code`, Links) "
    "bleibt erhalten; Code-Blöcke und URLs werden nicht übersetzt. Antworte nur mit dem JSON-Objekt {\"items\": [...]}."
)
_AGENTS: dict[str, object] = {}


async def run_translator(payload: dict, model: str) -> TranslationOutput:
    """Default translator: one ADK agent call with structured output. Tests replace this."""
    from google.adk.agents import LlmAgent

    from app.weather_risk import workflow

    agent = _AGENTS.get(model)
    if agent is None:
        agent = _AGENTS[model] = LlmAgent(
            name="chat_translator", model=model, description="Translates agent texts for display",
            instruction=_INSTRUCTION, output_schema=TranslationOutput,
        )
    return await workflow.run_agent(agent, payload, TranslationOutput)  # type: ignore[arg-type]


Translator = Callable[[dict, str], Awaitable[TranslationOutput]]


@dataclass
class TranslationResult:
    status: TranslationStatus
    texts: dict[str, str] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    attempts: int = 0
    model: str = ""


class TranslationService:
    """Translates the agent texts of one workflow; bounded by timeout and retries."""

    def __init__(self, settings: TranslationSettings | None = None, translator: Translator | None = None):
        self.settings = settings or load_translation_settings()
        self.translator = translator

    async def translate_agent_result(
        self, result: dict[str, str], source_lang: str, target_lang: str,
    ) -> TranslationResult:
        model = self.settings.model
        if source_lang == target_lang:
            return TranslationResult("ORIGINAL", model=model)
        if not self.settings.enabled:
            return TranslationResult("DISABLED", model=model)
        if not result:
            return TranslationResult("TRANSLATED", model=model)
        if len(result) > MAX_SEGMENTS:
            return TranslationResult("REJECTED", problems=["TOO_MANY_TEXTS"], model=model)
        payload = {
            "source_language": LANGUAGE_NAMES[source_lang], "target_language": LANGUAGE_NAMES[target_lang],
            "items": [{"key": key, "text": text} for key, text in result.items()],
        }
        translator = self.translator or run_translator
        problems: list[str] = []
        errors = 0
        attempts = 0
        for attempts in range(1, self.settings.max_retries + 2):
            try:
                output = await asyncio.wait_for(translator(payload, model), self.settings.timeout_seconds)
            except Exception:  # provider down, timeout, invalid JSON – details never leave the server
                errors += 1
                continue
            translated = {item.key: item.text for item in output.items}
            problems = check_translation(result, translated)
            if not problems:
                return TranslationResult("TRANSLATED", translated, attempts=attempts, model=model)
        if problems:
            return TranslationResult("REJECTED", problems=problems, attempts=attempts, model=model)
        return TranslationResult("UNAVAILABLE", attempts=attempts, model=model)


def record_translation(
    state: WeatherRiskWorkflowState, result: TranslationResult, source: str, target: str, segments: int,
    duration_ms: int,
) -> None:
    """Audit entry for every attempt; translated and rejected results are cached in the state."""
    if result.status in ("TRANSLATED", "REJECTED"):
        state.translations[target] = TranslationRecord(
            source_language=source, target_language=target, model=result.model,  # type: ignore[arg-type]
            status=result.status, texts=result.texts, problems=result.problems,  # type: ignore[arg-type]
        )
    state.record(
        "TRANSLATION", f"translation:{source}->{target}",
        f"Status={result.status}; Quelle={source}; Ziel={target}; Modell={result.model or '-'}; "
        f"Texte={segments}; Versuche={result.attempts}; Validierung="
        + ("OK" if result.status == "TRANSLATED" else (",".join(result.problems) or "-"))
        + "; Originaltexte unverändert",
    )
    # Logs: identifiers, statuses and counts only – no free text.
    log_event(
        "workflow.translation", workflow_id=state.workflow_id, source=source, target=target,
        status=result.status, segments=segments, attempts=result.attempts, problems=result.problems,
        duration_ms=duration_ms,
    )


def elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)
