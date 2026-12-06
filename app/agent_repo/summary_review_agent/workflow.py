"""Summarizer + external critique agent (A2A) as an ADK 2.x ``Workflow`` graph.

CODE CONTROLS THE LOOP. THE LLMs ONLY SUMMARIZE AND EVALUATE.

    START → prepare ── Event(route="summarize") ──→ review_summarizer → record → critique_agent → judge
                    └─ Event(route="save") ───────→ save_summary   (short "save as PDF" message)
    judge ── Event(route="revise") ──→ review_summarizer     (at most MAX_REVISIONS times)
          └─ Event(route="done") ────→ finalize

* ``prepare`` (FunctionNode): splits the user message into original (uploaded file or pasted
  text), user instructions and UI language; resets the review state; returns the round-1
  request, which ADK passes to the summarizer as its node input.
* ``review_summarizer`` (LlmAgent, ``include_contents="none"``): sees only the request of the
  current round, not the chat history. Its only tools are okf_search and okf_read (team
  knowledge base, Lecture 4 "Add RAG or OKF"): in round 1 the LLM picks and reads the guideline
  for the document type.
* ``record`` (FunctionNode): stores the summary of this round in the state; after round 1 also
  the knowledge-base documents the summarizer read (from the okf_read responses). Revision
  rounds get them in the request, so they need no tool calls; ``finalize`` names them.
* ``critique_agent`` (``RemoteA2aAgent``): sends original + summary to the external agent.
* ``judge`` (FunctionNode): validates the evaluation, keeps the best version and decides the
  route. accept → done; revise → next round with the suggestions, until MAX_REVISIONS;
  critique failed → done, the summary is shown as "not evaluated" and the error is logged.
* ``finalize`` (FunctionNode): the chat answer – best summary plus a compact evaluation. If the
  typed text with the upload asks to save ("… als PDF speichern"), it also saves the best summary
  with the evaluation as appendix (``saving.py``, artifact via ``save_document``).
* ``save_summary`` (FunctionNode): a later short message like "Speichere das als PDF" saves the
  previous best summary without a new summary round.

Session state (all keys ``review_*``): original, instructions, language, round, summary,
evaluations (score per round), best (round, summary, score), status, feedback, save (format and
scope of a save request), file_name (name of the uploaded file), guidelines (knowledge-base
documents read in round 1: doc_id, title, version, content).

The guideline is named in the evaluation block, never in the summary: the critique agent would
judge a source line that is not in the original as unsupported content.

The critique agent never gets artifact access: it receives original and summary over A2A only.
"""

from __future__ import annotations

from typing import Any

import httpx
import structlog
from google.adk.agents import LlmAgent
from google.adk.events.event import Event
from google.adk.workflow import START, FunctionNode, Workflow
from google.genai import types

from app import config
from app.agent_repo.summary_review_agent import prompt
from app.agent_repo.summary_review_agent.saving import (
    build_document,
    detect_save_request,
    document_filename,
    is_save_command,
)
from app.agent_repo.summary_review_agent.critique import (
    CRITIQUE_AGENT_NAME,
    ORIGINAL_KEY,
    SUMMARY_KEY,
    CritiqueResult,
    build_critique_agent,
    parse_critique,
)
from app.context.artifacts.document_tools import save_document
from app.context.artifacts.filenames import display_filename
from app.context.knowledge import OkfToolset

logger = structlog.get_logger(__name__)

WORKFLOW_NAME = "summary_review_agent"
SUMMARIZER_NAME = "review_summarizer"
MAX_REVISIONS = 2
MAX_ROUNDS = 1 + MAX_REVISIONS
FILE_PREFIX = "[File: "

ROUND_KEY = "review_round"
EVALUATIONS_KEY = "review_evaluations"
BEST_KEY = "review_best"
STATUS_KEY = "review_status"
FEEDBACK_KEY = "review_feedback"
INSTRUCTIONS_KEY = "review_instructions"
LANGUAGE_KEY = "review_language"
SAVE_KEY = "review_save"
FILE_NAME_KEY = "review_file_name"
GUIDELINES_KEY = "review_guidelines"

# The summarizer only looks things up; overview and related are for the chat agent.
KNOWLEDGE_TOOLS = ["okf_search", "okf_read"]

ACCEPTED, MAX_REACHED, NOT_EVALUATED = "accepted", "max_revisions", "not_evaluated"


# ── Input ────────────────────────────────────────────────────────────────


def split_user_content(content: Any) -> tuple[str, str, str | None]:
    """(original, instructions, language) from the user message.

    An uploaded file is the original and the typed text its instructions; without a file the
    typed text is the original. The response-language hint of the chat is removed and returned
    as the language code.
    """
    from app.handlers.ws_connection_handler import RESPONSE_LANGUAGE_HINTS  # lazy: avoids an import cycle

    files: list[str] = []
    texts: list[str] = []
    for part in getattr(content, "parts", None) or []:
        text = part.text or ""
        if text.startswith(FILE_PREFIX):
            files.append(text.split("\n", 1)[1] if "\n" in text else "")
        elif text:
            texts.append(text)
    typed = "\n".join(texts).strip()
    language = None
    for code, hint in RESPONSE_LANGUAGE_HINTS.items():
        if typed.endswith(hint):
            typed, language = typed[: -len(hint)].strip(), code
            break
    if files:
        return "\n\n".join(item.strip() for item in files).strip(), typed, language
    return typed, "", language


def uploaded_file_name(content: Any) -> str | None:
    """Name of the first uploaded file ("[File: name]" line), or None."""
    for part in getattr(content, "parts", None) or []:
        text = part.text or ""
        if text.startswith(FILE_PREFIX):
            return text.split("\n", 1)[0][len(FILE_PREFIX):].rstrip("]").strip() or None
    return None


# ── Evaluation bookkeeping ───────────────────────────────────────────────


def score_entry(round_no: int, result: CritiqueResult) -> dict:
    return {"round": round_no, "overall_score": result.overall_score,
            "criteria": result.criteria.model_dump(), "verdict": result.verdict}


def better(candidate: dict, best: dict | None) -> bool:
    """Accepted beats revise, then higher overall score, then higher faithfulness; ties keep the later round."""
    if best is None:
        return True
    def key(entry: dict) -> tuple:
        return (entry["verdict"] == "accept", entry["overall_score"], entry["criteria"]["faithfulness"])
    return key(candidate) >= key(best)


def critique_error(ctx: Any) -> str:
    """The error ADK recorded for the last critique call (no content of the request)."""
    for event in reversed(ctx.session.events):
        if event.author == CRITIQUE_AGENT_NAME:
            return (event.error_message or "invalid answer")[:300]
    return "no answer"


# ── Nodes ────────────────────────────────────────────────────────────────


def prepare(ctx: Any, node_input: Any = None) -> Event:
    """Route: a short save command → ``save``; otherwise reset the review state → ``summarize``."""
    content = node_input or getattr(ctx, "user_content", None)
    original, instructions, language = split_user_content(content)
    file_name = uploaded_file_name(content)
    if file_name is None and is_save_command(original):
        request = detect_save_request(original)
        ctx.state[SAVE_KEY] = {"format": request.format, "scope": request.scope}
        if language:
            ctx.state[LANGUAGE_KEY] = language
        return Event(route="save")

    # Only the typed text next to an upload can ask to save; never the document itself.
    request = detect_save_request(instructions) if file_name else None
    ctx.state[SAVE_KEY] = {"format": request.format, "scope": request.scope} if request else None
    ctx.state[FILE_NAME_KEY] = file_name
    ctx.state[ORIGINAL_KEY] = original
    ctx.state[INSTRUCTIONS_KEY] = instructions
    ctx.state[LANGUAGE_KEY] = language
    ctx.state[ROUND_KEY] = 0
    ctx.state[SUMMARY_KEY] = ""
    ctx.state[EVALUATIONS_KEY] = []
    ctx.state[BEST_KEY] = None
    ctx.state[STATUS_KEY] = None
    ctx.state[FEEDBACK_KEY] = None
    ctx.state[GUIDELINES_KEY] = None  # None: not looked up yet; []: looked up, none applies
    return Event(route="summarize", output=prompt.first_request(original, instructions, language))


def record(ctx: Any, node_input: Any = None) -> None:
    """Store the summary of this round (and after round 1 the knowledge-base documents read)."""
    ctx.state[SUMMARY_KEY] = str(node_input or "").strip()
    ctx.state[ROUND_KEY] = int(ctx.state.get(ROUND_KEY) or 0) + 1
    if ctx.state.get(GUIDELINES_KEY) is None:
        ctx.state[GUIDELINES_KEY] = knowledge_reads(ctx)


def knowledge_reads(ctx: Any) -> list[dict]:
    """Documents the summarizer read with okf_read in this invocation, in reading order."""
    reads: dict[str, dict] = {}
    for event in ctx.session.events:
        if event.author != SUMMARIZER_NAME or event.invocation_id != ctx.invocation_id:
            continue
        for response in event.get_function_responses():
            result = response.response or {}
            if response.name == "okf_read" and result.get("status") == "ok" and result.get("doc_id"):
                reads.setdefault(result["doc_id"], {
                    "doc_id": result["doc_id"],
                    "title": result.get("title", ""),
                    "version": (result.get("source") or {}).get("version", ""),
                    "content": result.get("content", ""),
                })
    if reads:
        logger.info("Knowledge base used", doc_ids=list(reads))
    return list(reads.values())


def judge(ctx: Any, node_input: Any = None) -> Event:
    """Keep the best version and route: ``revise`` (next round) or ``done``."""
    round_no = int(ctx.state.get(ROUND_KEY) or 1)
    summary = ctx.state.get(SUMMARY_KEY, "")
    result = parse_critique(node_input)
    if result is None:
        logger.warning("Critique agent unavailable; summary not evaluated", round=round_no,
                       error=critique_error(ctx), critique_url=config.CRITIQUE_AGENT_URL)
        if ctx.state.get(BEST_KEY) is None:
            ctx.state[BEST_KEY] = {"round": round_no, "summary": summary, "evaluation": None}
        ctx.state[STATUS_KEY] = NOT_EVALUATED
        return Event(route="done")

    entry = score_entry(round_no, result)
    ctx.state[EVALUATIONS_KEY] = [*(ctx.state.get(EVALUATIONS_KEY) or []), entry]
    best = ctx.state.get(BEST_KEY)
    if better(entry, best.get("evaluation") if best else None):
        ctx.state[BEST_KEY] = {"round": round_no, "summary": summary, "evaluation": entry,
                               "issues": result.issues}
    ctx.state[FEEDBACK_KEY] = {"issues": result.issues, "suggestions": result.suggestions}
    logger.info("Critique received", round=round_no, overall_score=result.overall_score, verdict=result.verdict)

    if result.verdict == "accept":
        ctx.state[STATUS_KEY] = ACCEPTED
        return Event(route="done")
    if round_no >= MAX_ROUNDS:
        ctx.state[STATUS_KEY] = MAX_REACHED
        return Event(route="done")
    request = prompt.revision_request(
        ctx.state.get(ORIGINAL_KEY, ""), ctx.state.get(INSTRUCTIONS_KEY, ""), ctx.state.get(LANGUAGE_KEY),
        summary, result.overall_score, result.issues, result.suggestions,
        ctx.state.get(GUIDELINES_KEY) or [],
    )
    return Event(route="revise", output=request)


async def finalize(ctx: Any, node_input: Any = None) -> Event:
    """The chat answer: the best summary and a compact evaluation; saved if the user asked."""
    text = render_answer(ctx.state.get(BEST_KEY) or {}, ctx.state.get(EVALUATIONS_KEY) or [],
                         ctx.state.get(STATUS_KEY), ctx.state.get(LANGUAGE_KEY),
                         ctx.state.get(GUIDELINES_KEY))
    if ctx.state.get(SAVE_KEY):
        text += "\n\n" + await save_best_summary(ctx)
    return answer_event(ctx, text)


async def save_summary(ctx: Any, node_input: Any = None) -> Event:
    """A save command after a summary: save the previous best summary, no new round."""
    best = ctx.state.get(BEST_KEY) or {}
    if not best.get("summary"):
        return answer_event(ctx, labels_for(ctx)["nothing_to_save"])
    return answer_event(ctx, await save_best_summary(ctx))


async def save_best_summary(ctx: Any) -> str:
    """Save best summary + evaluation appendix via save_document; returns the chat line."""
    labels = labels_for(ctx)
    request = ctx.state.get(SAVE_KEY) or {}
    document = build_document(ctx.state.get(BEST_KEY) or {}, ctx.state.get(EVALUATIONS_KEY) or [],
                              ctx.state.get(STATUS_KEY), labels)
    result = await save_document(
        content=document,
        filename=document_filename(ctx.state.get(FILE_NAME_KEY), labels["file_stem"]),
        format=request.get("format", "md"),
        scope=request.get("scope", "session"),
        tool_context=ctx,  # ToolContext is an alias of Context (google/adk/tools/tool_context.py)
    )
    if result["status"] != "ok":
        logger.warning("Summary not saved", message=result["message"])
        return labels["save_failed"].format(message=result["message"])
    line = labels["saved"].format(filename=display_filename(result["filename"]), version=result["version"])
    return line + (labels["saved_user"] if result["filename"] != display_filename(result["filename"]) else "")


def answer_event(ctx: Any, text: str) -> Event:
    """Chat answer event; carries the artifact versions saved in this node.

    FunctionNode copies only ``state_delta`` from ``ctx.actions`` into the returned event
    (google/adk/workflow/_function_node.py ``_to_event``), so ``artifact_delta`` is added here.
    """
    event = Event(content=types.Content(role="model", parts=[types.Part(text=text)]))
    event.actions.artifact_delta.update(ctx.actions.artifact_delta)
    return event


def labels_for(ctx: Any) -> dict:
    return LABELS.get(ctx.state.get(LANGUAGE_KEY) or "", LABELS["de"])


# ── Answer ───────────────────────────────────────────────────────────────

LABELS = {
    "de": {"title": "Bewertung", "by": "Critique-Agent via A2A", "accept": "akzeptiert",
           "best": "nicht akzeptiert – beste von {n} Versionen", "round": "Version {r} von {n}",
           "not_evaluated": "nicht evaluiert", "unreachable": "der Critique-Agent war nicht erreichbar",
           "partial": "weitere Überarbeitung nicht evaluiert, gezeigt wird die beste bewertete Version",
           "criteria": {"faithfulness": "Treue", "coverage": "Abdeckung", "conciseness": "Prägnanz", "clarity": "Klarheit"},
           "history": "Verlauf", "issues": "Offene Punkte", "knowledge": "Wissensbasis"},
    "en": {"title": "Evaluation", "by": "critique agent via A2A", "accept": "accepted",
           "best": "not accepted – best of {n} versions", "round": "version {r} of {n}",
           "not_evaluated": "not evaluated", "unreachable": "the critique agent was not reachable",
           "partial": "further revision not evaluated, showing the best evaluated version",
           "criteria": {"faithfulness": "Faithfulness", "coverage": "Coverage", "conciseness": "Conciseness", "clarity": "Clarity"},
           "history": "History", "issues": "Open points", "knowledge": "Knowledge base"},
    "fr": {"title": "Évaluation", "by": "agent critique via A2A", "accept": "acceptée",
           "best": "non acceptée – meilleure de {n} versions", "round": "version {r} sur {n}",
           "not_evaluated": "non évaluée", "unreachable": "l’agent critique n’était pas joignable",
           "partial": "révision suivante non évaluée, la meilleure version évaluée est affichée",
           "criteria": {"faithfulness": "Fidélité", "coverage": "Couverture", "conciseness": "Concision", "clarity": "Clarté"},
           "history": "Historique", "issues": "Points ouverts", "knowledge": "Base de connaissances"},
    "ja": {"title": "評価", "by": "A2A 経由の批評エージェント", "accept": "承認",
           "best": "未承認 – {n} 版のうち最良", "round": "{n} 版中 {r} 版目",
           "not_evaluated": "未評価", "unreachable": "批評エージェントに接続できませんでした",
           "partial": "以降の改訂は未評価のため、評価済みの最良版を表示しています",
           "criteria": {"faithfulness": "忠実性", "coverage": "網羅性", "conciseness": "簡潔性", "clarity": "明瞭性"},
           "history": "経過", "issues": "残る課題", "knowledge": "ナレッジベース"},
}

# Saving (Lecture 4): document title and appendix, chat lines after saving.
SAVE_LABELS = {
    "de": {"document_title": "Zusammenfassung", "appendix": "Anhang: Bewertung", "score": "Gesamtnote",
           "version": "Version", "file_stem": "zusammenfassung",
           "saved": "💾 Gespeichert als **{filename}** (Version {version}) – siehe Tab „Artefakte“.",
           "saved_user": " Auch in späteren Sessions verfügbar.",
           "save_failed": "⚠️ Nicht gespeichert: {message}",
           "nothing_to_save": "Es gibt noch keine Zusammenfassung zum Speichern. Füge zuerst einen Text ein "
                              "oder lade eine Datei hoch."},
    "en": {"document_title": "Summary", "appendix": "Appendix: Evaluation", "score": "Overall score",
           "version": "Version", "file_stem": "summary",
           "saved": "💾 Saved as **{filename}** (version {version}) – see the Artifacts tab.",
           "saved_user": " Also available in later sessions.",
           "save_failed": "⚠️ Not saved: {message}",
           "nothing_to_save": "There is no summary to save yet. Paste a text or upload a file first."},
    "fr": {"document_title": "Résumé", "appendix": "Annexe : évaluation", "score": "Note globale",
           "version": "Version", "file_stem": "resume",
           "saved": "💾 Enregistré sous **{filename}** (version {version}) – voir l’onglet Artefacts.",
           "saved_user": " Disponible aussi dans les sessions suivantes.",
           "save_failed": "⚠️ Non enregistré : {message}",
           "nothing_to_save": "Il n’y a pas encore de résumé à enregistrer. Collez d’abord un texte ou "
                              "téléversez un fichier."},
    "ja": {"document_title": "要約", "appendix": "付録：評価", "score": "総合評価",
           "version": "版", "file_stem": "summary",
           "saved": "💾 **{filename}**（版 {version}）として保存しました。成果物タブをご覧ください。",
           "saved_user": " 以降のセッションでも利用できます。",
           "save_failed": "⚠️ 保存されませんでした: {message}",
           "nothing_to_save": "保存できる要約がまだありません。先にテキストを貼り付けるか、ファイルをアップロードしてください。"},
}
for _code, _extra in SAVE_LABELS.items():
    LABELS[_code].update(_extra)


def knowledge_line(guidelines: list[dict] | None, labels: dict) -> str:
    """'Wissensbasis: guidelines/x (2026-12-06 draft)', or '' if none was used."""
    if not guidelines:
        return ""
    return f"{labels['knowledge']}: " + ", ".join(f"{g['doc_id']} ({g['version']})" for g in guidelines)


def render_answer(best: dict, evaluations: list[dict], status: str | None, language: str | None,
                  guidelines: list[dict] | None = None) -> str:
    """Markdown: summary, then one compact evaluation block (with the guidelines used)."""
    labels = LABELS.get(language or "", LABELS["de"])
    summary = best.get("summary") or ""
    evaluation = best.get("evaluation")
    knowledge = knowledge_line(guidelines, labels)
    if evaluation is None:
        text = f"{summary}\n\n---\n**{labels['title']}:** ⚠️ {labels['not_evaluated']} – {labels['unreachable']}."
        return f"{text}\n{knowledge}" if knowledge else text

    rounds = len(evaluations)
    if status == ACCEPTED:
        verdict = f"✅ {labels['accept']}"
    elif status == NOT_EVALUATED:
        verdict = f"⚠️ {labels['partial']}"
    else:
        verdict = f"⚠️ {labels['best'].format(n=rounds)}"
    criteria = " · ".join(f"{labels['criteria'][name]} {value}" for name, value in evaluation["criteria"].items())
    lines = [
        summary, "", "---",
        f"**{labels['title']}** ({labels['by']}): **{evaluation['overall_score']}/10** · {verdict} · "
        f"{labels['round'].format(r=best['round'], n=rounds)}",
        criteria,
    ]
    if rounds > 1:
        lines.append(f"{labels['history']}: " + " → ".join(f"{e['overall_score']}/10" for e in evaluations))
    if status != ACCEPTED and best.get("issues"):
        lines.append(f"{labels['issues']}: " + "; ".join(best["issues"][:2]))
    if knowledge:
        lines.append(knowledge)
    return "\n".join(lines)


# ── Graph ────────────────────────────────────────────────────────────────


def build_review_summarizer(model: Any = None) -> LlmAgent:
    """The summarizer node: only the request of the current round; tools okf_search and okf_read."""
    return LlmAgent(
        name=SUMMARIZER_NAME,
        model=model or config.DEFAULT_LLM_MODEL,
        description="Summarizes an original text and revises the summary with reviewer feedback.",
        instruction=prompt.REVIEW_SUMMARIZER_INSTRUCTION,
        include_contents="none",
        tools=[OkfToolset(tool_filter=KNOWLEDGE_TOOLS)],
    )


def build_review_workflow(
    summarizer_model: Any = None,
    critique_url: str | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> Workflow:
    """The graph; model, URL and HTTP client can be replaced (tests use fakes, no network)."""
    summarizer = build_review_summarizer(summarizer_model)
    critique = build_critique_agent(critique_url, http_client)
    judge_node = FunctionNode(func=judge, name="judge")
    prepare_node = FunctionNode(func=prepare, name="prepare")
    return Workflow(
        name=WORKFLOW_NAME,
        description="Summarizes a text, has it evaluated by an external critique agent (A2A) and "
                    "revises it up to two times; code decides the loop and the best version.",
        edges=[
            (START, prepare_node),
            (prepare_node, {"summarize": summarizer, "save": FunctionNode(func=save_summary, name="save_summary")}),
            (summarizer, FunctionNode(func=record, name="record"), critique, judge_node),
            (judge_node, {"revise": summarizer, "done": FunctionNode(func=finalize, name="finalize")}),
        ],
    )
