"""Saving the final summary of the review workflow as Markdown or PDF artifact.

Code decides, like the rest of the workflow: a save request is recognized by keywords in the
user's typed text (never in the uploaded document), and only then the best summary is saved
with the critique evaluation as appendix. The LLMs never get a save tool here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from app.context.artifacts.filenames import sanitize_filename

# "speichern", "Speichere", "save", "export", "download", "enregistrer", "sauvegarder", "保存"
# Verb forms only: "Speicherort" or "Exporteure" are not a save request.
_SAVE = re.compile(
    r"\b((ab)?speicher(n|e|t|st)?|exportier(en|e|t)?|herunterlad(en|e)?|save|store|export|download"
    r"|enregistr(er|e|ez)|sauvegard(er|e|ez))\b|保存",
    re.IGNORECASE,
)
# No \b: in Unicode "PDFとして" has no word boundary after "PDF".
_PDF = re.compile(r"(?<![a-z])pdf(?![a-z])", re.IGNORECASE)
_KEEP = re.compile(
    r"\b(später|dauerhaft|behalten|aufbewahren|morgen|sessionübergreifend|later|keep|permanent\w*"
    r"|tomorrow|plus tard|garder)\b|後で",
    re.IGNORECASE,
)
# A message without upload counts as a save command for the previous summary only if it is short.
MAX_COMMAND_CHARS = 200


@dataclass(frozen=True)
class SaveRequest:
    format: Literal["md", "pdf"]
    scope: Literal["session", "user"]


def detect_save_request(text: str) -> SaveRequest | None:
    """The save request in the user's typed text, or None; PDF if named, otherwise Markdown."""
    if not text or not _SAVE.search(text):
        return None
    return SaveRequest(
        format="pdf" if _PDF.search(text) else "md",
        scope="user" if _KEEP.search(text) else "session",
    )


def is_save_command(text: str) -> bool:
    """Short typed message that only asks to save (e.g. "Speichere das als PDF")."""
    return len(text.strip()) <= MAX_COMMAND_CHARS and detect_save_request(text) is not None


def document_filename(file_name: str | None, stem: str) -> str:
    """'<stem>-<upload name>' or '<stem>' without extension; save_document sets it."""
    if file_name:
        base = sanitize_filename(file_name).rpartition(".")[0] or sanitize_filename(file_name)
        return sanitize_filename(f"{stem}-{base}", "")
    return stem


def build_document(best: dict, evaluations: list[dict], status: str | None, labels: dict) -> str:
    """Markdown: title, summary, then the critique evaluation as appendix (no emojis: PDF font)."""
    summary = (best.get("summary") or "").strip()
    lines = [f"# {labels['document_title']}", "", summary, "", "---", "",
             f"## {labels['appendix']} ({labels['by']})", ""]
    evaluation = best.get("evaluation")
    if evaluation is None:
        lines.append(f"{labels['not_evaluated']} – {labels['unreachable']}.")
        return "\n".join(lines) + "\n"

    rounds = len(evaluations)
    if status == "accepted":
        verdict = labels["accept"]
    elif status == "not_evaluated":
        verdict = labels["partial"]
    else:
        verdict = labels["best"].format(n=rounds)
    lines += [
        f"- **{labels['score']}:** {evaluation['overall_score']}/10 – {verdict}",
        f"- **{labels['version']}:** {labels['round'].format(r=best['round'], n=rounds)}",
    ]
    for name, value in evaluation["criteria"].items():
        lines.append(f"- **{labels['criteria'][name]}:** {value}/10")
    if rounds > 1:
        lines.append(f"- **{labels['history']}:** " + " → ".join(f"{e['overall_score']}/10" for e in evaluations))
    issues = best.get("issues") or []
    if issues:
        lines += ["", f"### {labels['issues']}", ""] + [f"- {issue}" for issue in issues]
    return "\n".join(lines) + "\n"
