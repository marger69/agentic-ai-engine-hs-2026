"""ADK toolset over the OKF knowledge base (knowledge/, see okf/ and docs/okf_overview.md).

Four read-only tools, meant to be used in this order:
okf_overview / okf_search  ->  okf_read  ->  okf_related.

Retrieval is keyword scoring with IDF weighting over title, tags, ID, description, headings
and body: no embeddings, no vector database, no cloud service. Every successful result
carries ``source = {doc_id, path, version}`` so the agent can cite where a rule came from.
"""

import difflib
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

import structlog
from google.adk.agents.readonly_context import ReadonlyContext
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.base_toolset import BaseToolset, ToolPredicate
from google.adk.tools.function_tool import FunctionTool
from pydantic import Field

from okf import Concept, OkfIndex, get_index

logger = structlog.get_logger(__name__)

# Must list okf.index.RELATION_TYPES plus UNTYPED_LINK (checked by a unit test): a Literal
# becomes an enum in the tool schema, so the model cannot invent a link type.
LinkType = Literal[
    "uses_format",
    "evaluated_by",
    "relates_to",
    "see_also",
    "example_of",
    "contrasts_with",
    "links_to",
]

DEFAULT_READ_CHARS = 4_000
MAX_READ_CHARS = 20_000  # same cap as load_document: long texts dilute the model's attention
MIN_READ_CHARS = 500
MAX_SEARCH_RESULTS = 20
MAX_OVERVIEW_DOCS = 100
SNIPPET_CHARS = 240

# Field weights for okf_search: a hit in the title says more than one in the body.
_FIELD_WEIGHTS: tuple[tuple[str, float], ...] = (
    ("title", 5.0),
    ("tags", 4.0),
    ("id", 3.0),
    ("description", 3.0),
    ("headings", 2.0),
    ("body", 1.0),
)
_STEM_MATCH = 0.9  # same stem: "zusammenfassen" ~ "zusammenfassung", "protokolle" ~ "protokoll"
_PARTIAL_MATCH = 0.6  # "protokoll" in "meeting-protokoll", "halluzination" for "halluzinationen"
_MIN_PARTIAL_LEN = 4
# A document word inside a longer query word: German compounds end in their head noun
# ("Sitzungsprotokoll" -> "protokoll"). Longer minimum, since short words hide everywhere.
_MIN_COMPOUND_PART_LEN = 5
_STOPWORDS = frozenset(
    "der die das den dem des ein eine einer eines einem und oder aber wie was wer wo ist sind "
    "zu zum zur von vom mit für fuer auf aus bei im in an am als ob nicht kein keine ich du "
    "es sie wir ihr man soll sollte muss werden wird wurde the a an of to in on for and or "
    "is are be how what which with".split()
)
_WORD = re.compile(r"\w+")
_HEADING = re.compile(r"^#{1,6}\s+(.+)$", re.MULTILINE)


# Light suffix stripping for German and English inflections; no dictionary, no dependency.
_SUFFIXES = ("ungen", "ung", "en", "er", "es", "e", "s", "n")
_MIN_STEM_LEN = 4


def _stem(word: str) -> str:
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= _MIN_STEM_LEN:
            return word[: -len(suffix)]
    return word


def _tokens(text: str) -> list[str]:
    return [t for t in _WORD.findall(text.casefold()) if len(t) >= 2 and t not in _STOPWORDS]


def _match(token: str, words: frozenset[str], stems: frozenset[str] = frozenset()) -> float:
    """1.0 for an exact word, _STEM_MATCH for the same stem, _PARTIAL_MATCH for a word part."""
    if token in words:
        return 1.0
    if _stem(token) in stems:
        return _STEM_MATCH
    if len(token) >= _MIN_PARTIAL_LEN and any(
        token in w
        or (len(w) >= _MIN_PARTIAL_LEN and token.startswith(w))
        or (len(w) >= _MIN_COMPOUND_PART_LEN and w in token)
        for w in words
    ):
        return _PARTIAL_MATCH
    return 0.0


@dataclass(frozen=True)
class _SearchDoc:
    concept: Concept
    fields: dict[str, frozenset[str]]
    stems: dict[str, frozenset[str]]
    body_tokens: tuple[str, ...]

    @classmethod
    def build(cls, concept: Concept) -> "_SearchDoc":
        body_tokens = tuple(_tokens(concept.body))
        fields = {
            "title": frozenset(_tokens(concept.title)),
            "tags": frozenset(_tokens(" ".join(concept.tags))),
            "id": frozenset(_tokens(concept.id.replace("-", " ").replace("/", " "))),
            "description": frozenset(_tokens(concept.description)),
            "headings": frozenset(_tokens(" ".join(_HEADING.findall(concept.body)))),
            "body": frozenset(body_tokens),
        }
        return cls(
            concept=concept,
            fields=fields,
            stems={name: frozenset(_stem(w) for w in words) for name, words in fields.items()},
            body_tokens=body_tokens,
        )

    def match(self, token: str, field: str) -> float:
        return _match(token, self.fields[field], self.stems[field])

    def matches(self, token: str) -> bool:
        return any(self.match(token, name) for name in self.fields)


def _snippet(body: str, tokens: list[str]) -> str:
    """The paragraph with the most query words, shortened around the first hit."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip() and not p.lstrip().startswith("#")]
    if not paragraphs:
        return ""

    def hits(paragraph: str) -> int:
        words = frozenset(_tokens(paragraph))
        stems = frozenset(_stem(w) for w in words)
        return sum(1 for t in tokens if _match(t, words, stems))

    best = " ".join(max(paragraphs, key=hits).split())
    if len(best) <= SNIPPET_CHARS:
        return best
    lowered = best.casefold()
    first = min((i for t in tokens if (i := lowered.find(t)) >= 0), default=0)
    start = max(0, min(first - SNIPPET_CHARS // 4, len(best) - SNIPPET_CHARS))
    text = best[start : start + SNIPPET_CHARS].strip()
    return ("…" if start else "") + text + ("…" if start + SNIPPET_CHARS < len(best) else "")


def _truncate(text: str, max_chars: int) -> str:
    """Cut at the last paragraph or line break before max_chars, if there is one nearby."""
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars]
    for sep in ("\n\n", "\n"):
        pos = cut.rfind(sep)
        if pos >= max_chars * 0.6:
            return cut[:pos].rstrip()
    return cut.rstrip()


def _error(message: str, **extra: Any) -> dict[str, Any]:
    return {"status": "error", "message": message, **extra}


class OkfToolset(BaseToolset):
    """okf_overview, okf_search, okf_read and okf_related over one OKF bundle.

    The bundle is read once per process on the first tool call (okf.get_index caches it);
    restart the app after editing knowledge/.
    """

    def __init__(
        self,
        root: str | Path | None = None,
        *,
        tool_filter: ToolPredicate | list[str] | None = None,
        tool_name_prefix: str | None = None,
    ) -> None:
        """root: bundle directory; None means $OKF_ROOT, else <repo>/knowledge.

        tool_filter: e.g. ["okf_search", "okf_read"] for an agent that only looks things up.
        """
        super().__init__(tool_filter=tool_filter, tool_name_prefix=tool_name_prefix)
        self._root = root
        self._search_docs: tuple[int, list[_SearchDoc]] | None = None
        self._tools: list[BaseTool] = [
            FunctionTool(self.okf_overview),
            FunctionTool(self.okf_search),
            FunctionTool(self.okf_read),
            FunctionTool(self.okf_related),
        ]

    async def get_tools(self, readonly_context: ReadonlyContext | None = None) -> list[BaseTool]:
        # get_tools_with_prefix() (ADK 2.15) does not apply tool_filter itself.
        return [tool for tool in self._tools if self._is_tool_selected(tool, readonly_context)]

    # -- helpers ----------------------------------------------------------------------

    def _index(self) -> OkfIndex:
        return get_index(self._root)

    def _search_index(self, index: OkfIndex) -> list[_SearchDoc]:
        if self._search_docs is None or self._search_docs[0] != id(index):
            self._search_docs = (id(index), [_SearchDoc.build(c) for c in index.concepts.values()])
        return self._search_docs[1]

    def _unknown_doc(self, index: OkfIndex, doc_id: str) -> dict[str, Any]:
        candidates = {c.id: c.id for c in index.concepts.values()}
        candidates.update({c.title.casefold(): c.id for c in index.concepts.values()})
        close = difflib.get_close_matches(doc_id.casefold().removesuffix(".md"), list(candidates), n=3, cutoff=0.5)
        suggestions = list(dict.fromkeys(candidates[c] for c in close))
        return _error(
            f"No document with doc_id '{doc_id}'. Use a doc_id exactly as okf_search or "
            "okf_overview return it, e.g. 'guidelines/scientific-paper'.",
            did_you_mean=suggestions,
        )

    @staticmethod
    def _brief(concept: Concept) -> dict[str, Any]:
        return {
            "doc_id": concept.id,
            "title": concept.title,
            "type": concept.type,
            "description": concept.description,
            "source": concept.source_ref(),
        }

    def _load(self, tool: str) -> OkfIndex | dict[str, Any]:
        try:
            return self._index()
        except FileNotFoundError as exc:
            logger.warning("OKF bundle not found", tool=tool, error=str(exc))
            return _error("The knowledge base is not available right now. Answer without it and say so.")
        except Exception:
            logger.warning("OKF bundle could not be loaded", tool=tool, root=str(self._root), exc_info=True)
            return _error("The knowledge base is not available right now. Answer without it and say so.")

    # -- tools --------------------------------------------------------------------------

    def okf_overview(self) -> dict:
        """List what the team knowledge base contains: every document with doc_id, type and description.

        The knowledge base holds the team's own rules for summaries: guidelines per document
        type (Guideline), quality criteria (Criterion), terms (GlossaryTerm) and output
        formats (OutputFormat). Call this first when you do not know which documents exist or
        which doc_type to filter by; otherwise go straight to okf_search. Then open a document
        with okf_read. Returns status, bundle (title, version), counts per type and
        documents (each with doc_id, title, type, description, source).
        """
        index = self._load("okf_overview")
        if isinstance(index, dict):
            return index
        concepts = sorted(index.concepts.values(), key=lambda c: (c.type, c.id))
        types: dict[str, int] = {}
        for concept in concepts:
            types[concept.type] = types.get(concept.type, 0) + 1
        bundle = index.bundle
        result: dict[str, Any] = {
            "status": "ok",
            "bundle": {
                "title": bundle.title,
                "description": bundle.description,
                "okf_version": bundle.okf_version,
                "updated": bundle.updated,
            },
            "total": len(concepts),
            "types": types,
            "documents": [self._brief(c) for c in concepts[:MAX_OVERVIEW_DOCS]],
            "source": {
                "doc_id": "index",
                "path": "index.md",
                "version": f"OKF {bundle.okf_version or '?'}, updated {bundle.updated or '?'}",
            },
        }
        if len(concepts) > MAX_OVERVIEW_DOCS:
            result["note"] = f"Only the first {MAX_OVERVIEW_DOCS} documents are listed; use okf_search."
        logger.info("okf_overview", total=len(concepts))
        return result

    def okf_search(
        self,
        query: Annotated[str, Field(description=(
            "Keywords, German or English, e.g. 'Meeting Protokoll Richtlinie' or "
            "'extraktiv abstraktiv'. Several words rank documents higher that contain all of them."
        ))],
        tags: Annotated[list[str] | None, Field(description=(
            "Only documents that have all of these tags, e.g. ['paper']. Usually leave empty."
        ))] = None,
        doc_type: Annotated[str | None, Field(description=(
            "Only this document type: 'Guideline' (how to summarize a document type), "
            "'Criterion' (quality criterion), 'GlossaryTerm' (definition) or "
            "'OutputFormat' (summary format). Empty for all types."
        ))] = None,
        limit: Annotated[int, Field(description="Maximum number of results, 1 to 20.")] = 5,
    ) -> dict:
        """Search the team knowledge base by keywords and get the best-matching documents.

        Use this before okf_read to find the right doc_id, e.g. the guideline for a meeting
        protocol (doc_type 'Guideline') or the definition of a term (doc_type 'GlossaryTerm').
        A result is only a pointer with a short snippet: open the document with okf_read
        before you rely on it. Returns status, results (doc_id, title, type, description,
        score, snippet, source) and, if nothing matched, a hint.
        """
        index = self._load("okf_search")
        if isinstance(index, dict):
            return index
        query_tokens = list(dict.fromkeys(_tokens(query or "")))
        if not query_tokens and not tags and not doc_type:
            return _error("Give a query (keywords), tags or a doc_type, or call okf_overview to see everything.")
        limit = max(1, min(int(limit), MAX_SEARCH_RESULTS))
        wanted_tags = {t.casefold() for t in tags or []}
        wanted_type = (doc_type or "").strip().casefold()

        all_docs = self._search_index(index)
        docs = [
            d
            for d in all_docs
            if (not wanted_type or d.concept.type.casefold() == wanted_type)
            and wanted_tags <= {t.casefold() for t in d.concept.tags}
        ]
        total = len(all_docs)
        idf = {t: math.log(1 + total / (1 + sum(1 for d in all_docs if d.matches(t)))) for t in query_tokens}

        scored: list[tuple[float, _SearchDoc]] = []
        for doc in docs:
            if not query_tokens:
                scored.append((0.0, doc))
                continue
            score, matched_idf = 0.0, 0.0
            for token in query_tokens:
                best = max(weight * doc.match(token, name) for name, weight in _FIELD_WEIGHTS)
                if best == 0:
                    continue
                matched_idf += idf[token]
                stem = _stem(token)
                frequency = sum(
                    1 for w in doc.body_tokens
                    if w == token or _stem(w) == stem or (len(token) >= _MIN_PARTIAL_LEN and token in w)
                )
                score += (best + 0.5 * math.log1p(frequency)) * idf[token]
            if matched_idf == 0:
                continue
            # Share of the query found, weighted by rarity: a document with all distinctive
            # words beats a title hit on one of them; a word found everywhere counts little.
            score *= matched_idf / sum(idf.values())
            if doc.concept.status == "deprecated":
                score *= 0.5
            scored.append((score, doc))
        scored.sort(key=lambda item: (-item[0], item[1].concept.id))

        results = []
        for score, doc in scored[:limit]:
            hit = self._brief(doc.concept)
            hit["score"] = round(score, 2)
            hit["snippet"] = _snippet(doc.concept.body, query_tokens)
            if doc.concept.status == "deprecated":
                hit["deprecated"] = True
            results.append(hit)
        logger.info("okf_search", query=query, tags=tags, doc_type=doc_type, hits=len(scored))
        result: dict[str, Any] = {"status": "ok", "query": query, "total_matches": len(scored), "results": results}
        if not results:
            known_types = sorted({c.type for c in index.concepts.values()})
            result["hint"] = (
                f"Nothing matched. Try other or fewer keywords, drop tags/doc_type "
                f"(types: {', '.join(known_types)}), or call okf_overview."
            )
        return result

    def okf_read(
        self,
        doc_id: Annotated[str, Field(description=(
            "The doc_id exactly as okf_search or okf_overview returned it, "
            "e.g. 'guidelines/meeting-minutes'."
        ))],
        max_chars: Annotated[int, Field(description=(
            "Maximum characters of the document text to return, 500 to 20000. Default 4000."
        ))] = DEFAULT_READ_CHARS,
    ) -> dict:
        """Read one knowledge-base document in full: its text plus metadata and source.

        Call it after okf_search or okf_overview gave you the doc_id. Follow the document's
        rules in your answer and cite its doc_id. If 'truncated' is true, the text was cut;
        call again with a larger max_chars only if the missing part matters. Returns status,
        doc_id, title, type, description, tags, doc_status, content, truncated, total_chars,
        related (doc_ids this document links to, for okf_related), references and source.
        """
        index = self._load("okf_read")
        if isinstance(index, dict):
            return index
        concept = index.get(doc_id or "")
        if concept is None:
            return self._unknown_doc(index, doc_id or "")
        max_chars = max(MIN_READ_CHARS, min(int(max_chars), MAX_READ_CHARS))
        body = concept.body.strip()
        content = _truncate(body, max_chars)
        truncated = len(content) < len(body)
        result: dict[str, Any] = {
            "status": "ok",
            "doc_id": concept.id,
            "title": concept.title,
            "type": concept.type,
            "description": concept.description,
            "tags": list(concept.tags),
            "doc_status": concept.status,
            "content": content,
            "truncated": truncated,
            "total_chars": len(body),
            "related": [
                {"doc_id": link.target, "link_type": link.link_type}
                for link in index.outgoing.get(concept.id, [])
            ],
            "references": [
                {k: s[k] for k in ("title", "resource") if k in s} for s in concept.sources
            ],
            "source": concept.source_ref(),
        }
        if truncated:
            result["note"] = (
                f"Truncated: showing {len(content)} of {len(body)} characters. "
                f"Call okf_read again with max_chars up to {MAX_READ_CHARS} if you need the rest."
            )
        if concept.status == "deprecated":
            result["warning"] = "This document is deprecated" + (
                f"; use '{concept.frontmatter['superseded_by']}' instead." if concept.frontmatter.get("superseded_by") else "."
            )
        logger.info("okf_read", doc_id=concept.id, chars=len(content), truncated=truncated)
        return result

    def okf_related(
        self,
        doc_id: Annotated[str, Field(description="The doc_id of a document, e.g. 'guidelines/scientific-paper'.")],
        link_type: Annotated[LinkType | None, Field(description=(
            "Only links of this type: uses_format (guideline -> output format), evaluated_by "
            "(-> quality criterion), relates_to, see_also, example_of, contrasts_with "
            "(opposite term), links_to (untyped link). Empty for all."
        ))] = None,
    ) -> dict:
        """Find documents linked to a document, in both directions, with the type of each link.

        Use it after okf_read to follow a guideline to its output format (uses_format) and
        quality criteria (evaluated_by), or a term to its opposite (contrasts_with). outgoing
        are links from this document, incoming are links from other documents to it. Returns
        status, doc_id, outgoing and incoming (each with doc_id, title, type, link_type,
        source) and the source of the document itself. Read a linked document with okf_read.
        """
        index = self._load("okf_related")
        if isinstance(index, dict):
            return index
        concept = index.get(doc_id or "")
        if concept is None:
            return self._unknown_doc(index, doc_id or "")
        if link_type is not None and link_type not in LinkType.__args__:
            return _error(f"Unknown link_type '{link_type}'. Allowed: {', '.join(LinkType.__args__)}.")

        def describe(other_id: str, link_type_: str) -> dict[str, Any]:
            other = index.concepts[other_id]
            return {**self._brief(other), "link_type": link_type_}

        outgoing = [
            describe(link.target, link.link_type)
            for link in index.outgoing.get(concept.id, [])
            if link_type is None or link.link_type == link_type
        ]
        incoming = [
            describe(link.source, link.link_type)
            for link in index.incoming.get(concept.id, [])
            if link_type is None or link.link_type == link_type
        ]
        for item in outgoing + incoming:
            item.pop("description")
        logger.info("okf_related", doc_id=concept.id, link_type=link_type, outgoing=len(outgoing), incoming=len(incoming))
        return {
            "status": "ok",
            "doc_id": concept.id,
            "title": concept.title,
            "outgoing": outgoing,
            "incoming": incoming,
            "source": concept.source_ref(),
        }


__all__ = ["LinkType", "OkfToolset"]
