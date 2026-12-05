"""Display translation of LLM chat answers (Welcome / Summarizer agents) – category B.

The chat agents answer in the UI language that was active when the message was sent. After
a language switch the browser asks here, ONCE per message and language, for a display
translation of the answers already in the history. All answers of one request are translated
in one bundled call per source language, with the same checks as the workflow agent texts
(same numbers, same codes, same entries); a failed check keeps the original. Nothing is
stored on the server (the chat history lives only in the page); the browser caches the
result. Logs carry ids, languages, statuses and counts only – never the texts.
"""

import logging
import time

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.weather_risk import translation
from app.weather_risk.observability import log_event
from app.weather_risk.state import OutputLanguage

logger = logging.getLogger(__name__)
chat_translation_router = APIRouter(prefix="/api/v1", tags=["chat translation"])


class ChatText(BaseModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,40}$")
    text: str = Field(min_length=1, max_length=20000)
    source_language: OutputLanguage


class ChatTranslationRequest(BaseModel):
    target_language: OutputLanguage
    items: list[ChatText] = Field(min_length=1, max_length=40)


class ChatTranslationResult(BaseModel):
    status: translation.TranslationStatus
    text: str | None = None  # only when TRANSLATED


class ChatTranslationResponse(BaseModel):
    target_language: OutputLanguage
    results: dict[str, ChatTranslationResult]


@chat_translation_router.post("/chat/translations", response_model=ChatTranslationResponse)
async def translate_chat_texts(request: ChatTranslationRequest) -> ChatTranslationResponse:
    try:
        service = translation.TranslationService(translation.load_translation_settings())
    except ValueError:
        logger.error("Invalid chat translation configuration")
        service = translation.TranslationService(translation.TranslationSettings(enabled=False))
    groups: dict[str, dict[str, str]] = {}
    for item in request.items:
        groups.setdefault(item.source_language, {})[item.id] = item.text
    results: dict[str, ChatTranslationResult] = {}
    for source, texts in groups.items():
        started = time.perf_counter()
        result = await service.translate_agent_result(texts, source, request.target_language)
        for key in texts:
            results[key] = ChatTranslationResult(
                status=result.status, text=result.texts.get(key) if result.status == "TRANSLATED" else None,
            )
        if result.status != "ORIGINAL":
            log_event(
                "chat.translation", source=source, target=request.target_language, status=result.status,
                segments=len(texts), attempts=result.attempts, problems=result.problems,
                duration_ms=translation.elapsed_ms(started),
            )
    return ChatTranslationResponse(target_language=request.target_language, results=results)
