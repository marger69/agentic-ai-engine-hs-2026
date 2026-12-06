"""Split an OKF file into YAML 1.2 frontmatter and Markdown body, and find its links."""

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from urllib.parse import unquote

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError


class FrontmatterError(ValueError):
    """The frontmatter block is not closed, not valid YAML or not a mapping."""


@dataclass(frozen=True)
class RawLink:
    """A Markdown link as written in a file (fragment removed, %-escapes decoded)."""

    text: str
    target: str
    line: int


_CLOSING = re.compile(r"^(?:---|\.\.\.)[ \t]*$", re.MULTILINE)
_FENCE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})")
_INLINE_CODE = re.compile(r"(`+)[^\n]*?\1")
# [text](target) or [text](<target> "title"); not images (![...]).
_INLINE_LINK = re.compile(
    r"(?<!!)\[(?P<text>(?:[^\[\]\n]|\[[^\]\n]*\])*)\]"
    r"\(\s*(?:<(?P<angle>[^>\n]+)>|(?P<target>[^)\s]+))(?:\s+\"[^\"\n]*\")?\s*\)"
)
# Reference definition "[label]: target"; footnotes ([^id]: ...) are not links.
_REF_DEFINITION = re.compile(r"^[ ]{0,3}\[(?P<label>[^\]^\n][^\]\n]*)\]:\s*<?(?P<target>[^\s>]+)>?")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def _yaml() -> YAML:
    # Safe loader, YAML 1.2 core schema: "yes"/"on" stay strings, duplicate keys raise.
    return YAML(typ="safe", pure=True)


def _plain(value: Any) -> Any:
    """Turn YAML dates into ISO strings so callers only see JSON-like values."""
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def split_frontmatter(text: str) -> tuple[dict[str, Any] | None, str, int]:
    """Return (frontmatter or None, body, 1-based line where the body starts).

    Raises FrontmatterError when a frontmatter block is opened but broken.
    """
    text = text.lstrip("﻿").replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return None, text, 1
    closing = _CLOSING.search(text, 4)
    if closing is None:
        raise FrontmatterError("frontmatter is not closed with '---'")
    raw = text[4 : closing.start()]
    body = text[closing.end() :].removeprefix("\n")
    try:
        data = _yaml().load(raw)
    except YAMLError as exc:
        problem = getattr(exc, "problem", None) or str(exc).strip().splitlines()[0]
        mark = getattr(exc, "problem_mark", None)
        where = f" (line {mark.line + 2})" if mark is not None else ""  # +1 for '---', +1 1-based
        raise FrontmatterError(f"invalid YAML{where}: {problem}") from exc
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise FrontmatterError("frontmatter must be a YAML mapping")
    return _plain(data), body, raw.count("\n") + 3


def is_external(target: str) -> bool:
    """True for URLs and other scheme links (https:, mailto:), which are not checked."""
    return bool(_SCHEME.match(target))


def extract_links(body: str, first_line: int = 1) -> list[RawLink]:
    """Find inline and reference-definition links outside code blocks and code spans."""
    links: list[RawLink] = []
    fence: str | None = None
    for offset, line in enumerate(body.split("\n")):
        marker = _FENCE.match(line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token[0] * len(token)
            elif token.startswith(fence):
                fence = None
            continue
        if fence is not None:
            continue
        visible = _INLINE_CODE.sub(lambda m: " " * len(m.group(0)), line)
        found = [
            (m.group("text"), m.group("angle") or m.group("target"))
            for m in _INLINE_LINK.finditer(visible)
        ]
        ref = _REF_DEFINITION.match(visible)
        if ref:
            found.append((ref.group("label"), ref.group("target")))
        for text, target in found:
            target = unquote(target.split("#", 1)[0])
            if target:  # "#anchor" alone points into the same file
                links.append(RawLink(text=text.strip(), target=target, line=first_line + offset))
    return links
