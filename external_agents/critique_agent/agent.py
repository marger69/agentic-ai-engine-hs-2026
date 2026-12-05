"""The critique agent: an ADK ``LlmAgent`` that judges a summary against its original.

Agent logic only; the A2A server lives in ``server.py``.
"""

from __future__ import annotations

import logging
import os
import re

from google.adk.agents import LlmAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from pydantic import ValidationError

from prompt import CRITIQUE_INSTRUCTION
from schema import SummaryEvaluation, enforce_verdict_rule, incomplete_input_evaluation

logger = logging.getLogger("critique_agent")

DEFAULT_MODEL = "gemini-3.5-flash"  # same Flash model as the main project (.env.example)
_TAG = {name: re.compile(rf"<{name}>(.*?)</{name}>", re.DOTALL | re.IGNORECASE) for name in ("ORIGINAL", "SUMMARY")}


def split_input(text: str) -> dict[str, str]:
    """The non-empty ORIGINAL and SUMMARY sections of a request text."""
    found = {}
    for name, pattern in _TAG.items():
        match = pattern.search(text or "")
        if match and match.group(1).strip():
            found[name] = match.group(1).strip()
    return found


def _text_of(content: types.Content | None) -> str:
    if not content or not content.parts:
        return ""
    return "".join(part.text for part in content.parts if part.text and not part.thought)


def _json_response(evaluation: SummaryEvaluation) -> LlmResponse:
    return LlmResponse(content=types.Content(role="model", parts=[types.Part(text=evaluation.model_dump_json())]))


def check_input(callback_context: CallbackContext, llm_request: LlmRequest) -> LlmResponse | None:
    """Before the model: answer an incomplete request in code, without an LLM call."""
    found = split_input(_text_of(callback_context.user_content))
    missing = [name for name in _TAG if name not in found]
    if missing:
        logger.info("Incomplete request, missing=%s; no LLM call", ",".join(missing))
        return _json_response(incomplete_input_evaluation(missing))
    return None


def apply_verdict_rule(callback_context: CallbackContext, llm_response: LlmResponse) -> LlmResponse | None:
    """After the model: validate the JSON and let code, not the model, decide the verdict."""
    if llm_response.partial:
        return None
    text = _text_of(llm_response.content)
    if not text.strip():
        return None
    try:
        evaluation = SummaryEvaluation.model_validate_json(text)
    except ValidationError:
        logger.warning("Model output does not match the evaluation schema; passed on unchanged")
        return None
    corrected = enforce_verdict_rule(evaluation)
    if corrected.verdict == evaluation.verdict:
        return None
    logger.info("Verdict corrected by rule: %s -> %s", evaluation.verdict, corrected.verdict)
    return llm_response.model_copy(update={"content": _json_response(corrected).content})


def build_agent(model: str | BaseLlm | None = None) -> LlmAgent:
    """The critique agent; ``model`` can be replaced (e.g. a fake model in tests)."""
    return LlmAgent(
        name="critique_agent",
        model=model or os.getenv("CRITIQUE_MODEL", DEFAULT_MODEL),
        description="Evaluates a summary against its original text (faithfulness, coverage, "
                    "conciseness, clarity) and returns scores, issues, suggestions and a verdict.",
        instruction=CRITIQUE_INSTRUCTION,
        output_schema=SummaryEvaluation,
        generate_content_config=types.GenerateContentConfig(temperature=0),
        before_model_callback=check_input,
        after_model_callback=apply_verdict_rule,
    )
