"""Build the in-memory index of an OKF bundle and validate it on the way.

Validation never rejects the bundle (OKF v0.3 §10: consumers tolerate broken links and
missing optional fields). Broken files are skipped and reported as issues instead.
"""

import logging
import re
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any

from okf.config import resolve_root
from okf.model import BundleInfo, Concept, Issue, Link, Severity
from okf.parser import FrontmatterError, RawLink, extract_links, is_external, split_frontmatter

logger = logging.getLogger("okf")

RESERVED_FILES = frozenset({"index.md", "log.md"})
STATUS_VALUES = frozenset({"draft", "stable", "deprecated"})
SPEC_FIELDS = frozenset(
    {
        "type",
        "title",
        "description",
        "tags",
        "resource",
        "sources",
        "generated",
        "verified",
        "status",
        "superseded_by",
        "stale_after",
    }
)
RECOMMENDED_FIELDS = ("title", "description", "tags")
# Own convention (knowledge/README.md): typed relations in an extension key, because
# OKF v0.3 links are untyped (typed relations are deferred, spec §12.2).
RELATIONS_KEY = "x-aae-relations"
RELATION_TYPES = frozenset(
    {"uses_format", "evaluated_by", "relates_to", "see_also", "example_of", "contrasts_with"}
)
UNTYPED_LINK = "links_to"

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}([T ][0-9:.+\-Z]+)?$")
_LOG_HEADING = re.compile(r"^#\s+(.+?)\s*$", re.MULTILINE)

_LOG_LEVEL: dict[Severity, int] = {
    "error": logging.ERROR,
    "warning": logging.WARNING,
    "info": logging.DEBUG,
}


@dataclass
class OkfIndex:
    """All concepts of one bundle, their links in both directions, and what was wrong."""

    root: Path
    bundle: BundleInfo
    concepts: dict[str, Concept]
    outgoing: dict[str, list[Link]]
    incoming: dict[str, list[Link]]
    issues: list[Issue] = field(default_factory=list)
    external_links: int = 0

    def get(self, doc_id: str) -> Concept | None:
        """Look up a concept; tolerates a leading '/', a '.md' suffix and other casing."""
        key = doc_id.strip().replace("\\", "/").lstrip("/").removesuffix(".md")
        if key in self.concepts:
            return self.concepts[key]
        folded = key.casefold()
        return next((c for k, c in self.concepts.items() if k.casefold() == folded), None)

    def issues_of(self, severity: Severity) -> list[Issue]:
        return [i for i in self.issues if i.severity == severity]


@dataclass
class _Pending:
    """A parsed file whose links are resolved once every concept is known."""

    rel_path: str
    links: list[RawLink]
    relations: list[dict[str, Any]]
    concept_id: str | None


class _Builder:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.issues: list[Issue] = []
        self.concepts: dict[str, Concept] = {}
        self.pending: list[_Pending] = []
        self.bundle = BundleInfo()
        self.root_log_updated: str | None = None
        self.listed_in_index: dict[str, set[str]] = {}  # directory -> files listed there

    def issue(self, severity: Severity, code: str, path: str, msg: str, line: int | None = None):
        self.issues.append(Issue(severity, code, path, msg, line))

    # -- pass 1: files ----------------------------------------------------------------

    def scan(self) -> None:
        files = sorted(
            p
            for p in self.root.rglob("*")
            if p.is_file()
            and p.suffix.lower() == ".md"
            and not any(part.startswith(".") for part in p.relative_to(self.root).parts)
        )
        for path in files:
            rel = path.relative_to(self.root).as_posix()
            try:
                text = path.read_text(encoding="utf-8")
                frontmatter, body, body_line = split_frontmatter(text)
            except (OSError, UnicodeDecodeError) as exc:
                self.issue("error", "unreadable", rel, str(exc))
                continue
            except FrontmatterError as exc:
                self.issue("error", "invalid-frontmatter", rel, f"{exc}; file skipped")
                continue
            name = path.name.lower()
            if name == "index.md":
                self._index_file(rel, frontmatter, body, body_line)
            elif name == "log.md":
                self._log_file(rel, frontmatter, body)
            else:
                self._concept_file(path, rel, frontmatter, body, body_line)

    def _index_file(self, rel: str, fm: dict | None, body: str, body_line: int) -> None:
        links = extract_links(body, body_line)
        directory = rel.rpartition("/")[0]
        self.listed_in_index[directory] = {
            self._join(directory, link.target) for link in links if not is_external(link.target)
        }
        self.pending.append(_Pending(rel, links, [], None))
        if rel != "index.md":
            if fm is not None:
                self.issue("warning", "index-frontmatter", rel, "only the root index.md may have frontmatter")
            return
        fm = fm or {}
        version = fm.get("okf_version")
        if version is None:
            self.issue("warning", "missing-okf-version", rel, "root index.md has no okf_version")
        elif not isinstance(version, str):
            self.issue("warning", "invalid-field", rel, f"okf_version should be a quoted string, got {version!r}")
        self.bundle = BundleInfo(
            okf_version=None if version is None else str(version),
            title=fm.get("title"),
            description=fm.get("description"),
            license=fm.get("license"),
        )

    def _log_file(self, rel: str, fm: dict | None, body: str) -> None:
        if fm is not None:
            self.issue("warning", "log-frontmatter", rel, "log.md must not have frontmatter")
        headings = _LOG_HEADING.findall(body)
        bad = [h for h in headings if not _ISO_DATE.match(h)]
        if bad:
            self.issue("warning", "log-heading", rel, f"headings must be dates (YYYY-MM-DD): {bad}")
        dates = [h for h in headings if _ISO_DATE.match(h)]
        if dates != sorted(dates, reverse=True):
            self.issue("warning", "log-order", rel, "log entries must be newest first")
        if rel == "log.md" and dates:
            self.root_log_updated = max(dates)

    def _concept_file(self, path: Path, rel: str, fm: dict | None, body: str, body_line: int) -> None:
        if fm is None:
            self.issue("info", "not-a-concept", rel, "no frontmatter; skipped (not an OKF concept)")
            return
        doc_type = fm.get("type")
        if not isinstance(doc_type, str) or not doc_type.strip():
            self.issue("error", "missing-type", rel, "required field 'type' is missing or empty; file skipped")
            return
        concept_id = rel[: -len(".md")] if rel.lower().endswith(".md") else rel
        clash = next((k for k in self.concepts if k.casefold() == concept_id.casefold()), None)
        if clash is not None:
            self.issue(
                "error",
                "duplicate-id",
                rel,
                f"ID '{concept_id}' collides with '{clash}' (IDs differ only in case); file skipped",
            )
            return
        self._check_fields(rel, fm)
        generated = fm.get("generated") if isinstance(fm.get("generated"), dict) else {}
        concept = Concept(
            id=concept_id,
            path=path,
            rel_path=rel,
            type=doc_type.strip(),
            title=str(fm.get("title") or concept_id.rpartition("/")[2]),
            description=str(fm.get("description") or ""),
            tags=tuple(str(t) for t in fm.get("tags") or [] if isinstance(fm.get("tags"), list)),
            status=fm.get("status") if isinstance(fm.get("status"), str) else None,
            generated_by=_str_or_none(generated.get("by")),
            generated_at=_str_or_none(generated.get("at")),
            verified=tuple(v for v in fm.get("verified") or [] if isinstance(v, dict))
            if isinstance(fm.get("verified"), list)
            else (),
            frontmatter=fm,
            body=body,
            sources=tuple(s for s in fm.get("sources") or [] if isinstance(s, dict))
            if isinstance(fm.get("sources"), list)
            else (),
        )
        self.concepts[concept_id] = concept
        relations = self._check_relations(rel, fm.get(RELATIONS_KEY))
        self.pending.append(_Pending(rel, extract_links(body, body_line), relations, concept_id))

    def _check_fields(self, rel: str, fm: dict[str, Any]) -> None:
        missing = [f for f in RECOMMENDED_FIELDS if not fm.get(f)]
        if missing:
            self.issue("warning", "missing-recommended", rel, f"recommended field(s) missing: {', '.join(missing)}")
        unknown = sorted(k for k in fm if k not in SPEC_FIELDS and not k.startswith("x-"))
        if unknown:
            self.issue("warning", "unknown-field", rel, f"not in OKF v0.3 and not x-*: {', '.join(unknown)}")
        tags = fm.get("tags")
        if tags is not None and not (isinstance(tags, list) and all(isinstance(t, str) for t in tags)):
            self.issue("error", "invalid-field", rel, "tags must be a list of strings")
        status = fm.get("status")
        if status is not None and status not in STATUS_VALUES:
            self.issue("error", "invalid-field", rel, f"status must be one of {sorted(STATUS_VALUES)}, got {status!r}")
        if status == "deprecated" and not fm.get("superseded_by"):
            self.issue("info", "deprecated", rel, "deprecated without superseded_by")
        generated = fm.get("generated")
        if generated is not None:
            self._check_actor_entry(rel, "generated", generated)
        verified = fm.get("verified")
        if verified is not None:
            if not isinstance(verified, list):
                self.issue("error", "invalid-field", rel, "verified must be a list of {by, at}")
            else:
                for entry in verified:
                    self._check_actor_entry(rel, "verified", entry)
        sources = fm.get("sources")
        if sources is not None:
            if not isinstance(sources, list):
                self.issue("error", "invalid-field", rel, "sources must be a list")
            elif any(not isinstance(s, dict) or not s.get("resource") for s in sources):
                self.issue("error", "invalid-source", rel, "every sources entry needs a resource")
        stale_after = fm.get("stale_after")
        if stale_after is not None:
            if not isinstance(stale_after, str) or not _ISO_DATE.match(stale_after):
                self.issue("error", "invalid-field", rel, "stale_after must be an ISO date")
            elif stale_after[:10] < date.today().isoformat():
                self.issue("warning", "stale", rel, f"stale since {stale_after[:10]}")

    def _check_actor_entry(self, rel: str, name: str, entry: Any) -> None:
        if not isinstance(entry, dict) or not entry.get("by") or not entry.get("at"):
            self.issue("error", "invalid-field", rel, f"{name} needs 'by' and 'at'")
        elif not _ISO_DATE.match(str(entry["at"])):
            self.issue("error", "invalid-field", rel, f"{name}.at must be an ISO date, got {entry['at']!r}")

    def _check_relations(self, rel: str, raw: Any) -> list[dict[str, Any]]:
        if raw is None:
            return []
        if not isinstance(raw, list):
            self.issue("error", "invalid-relation", rel, f"{RELATIONS_KEY} must be a list of {{type, target}}")
            return []
        valid = []
        for entry in raw:
            if not isinstance(entry, dict) or not entry.get("type") or not entry.get("target"):
                self.issue("error", "invalid-relation", rel, f"{RELATIONS_KEY} entry needs type and target: {entry!r}")
                continue
            if entry["type"] not in RELATION_TYPES:
                self.issue("warning", "unknown-relation-type", rel, f"unknown relation type {entry['type']!r}")
            valid.append(entry)
        return valid

    # -- pass 2: links ----------------------------------------------------------------

    @staticmethod
    def _join(directory: str, target: str) -> str:
        """Resolve a link target to a bundle-relative path; '..' above the root gives ''."""
        parts = [] if target.startswith("/") else [p for p in directory.split("/") if p]
        for part in target.split("/"):
            if part in ("", "."):
                continue
            if part == "..":
                if not parts:
                    return ""
                parts.pop()
            else:
                parts.append(part)
        return "/".join(parts)

    def _resolve(self, rel: str, target: str, line: int | None, code: str) -> str | None:
        """Return the concept ID a link points to, or None; log broken links."""
        resolved = self._join(rel.rpartition("/")[0], target)
        if not resolved:
            self.issue("warning", "link-outside-bundle", rel, f"{target} points outside the bundle", line)
            return None
        path = self.root / resolved
        if not path.exists():
            self.issue("warning", code, rel, f"{target} does not exist", line)
            return None
        concept_id = resolved.removesuffix(".md")
        return concept_id if concept_id in self.concepts else None

    def link(self) -> tuple[dict[str, list[Link]], dict[str, list[Link]], int]:
        outgoing: dict[str, list[Link]] = defaultdict(list)
        incoming: dict[str, list[Link]] = defaultdict(list)
        external = 0
        for item in self.pending:
            seen: set[tuple[str, str]] = set()
            typed_targets: set[str] = set()
            for relation in item.relations:
                target = self._resolve(item.rel_path, str(relation["target"]), None, "broken-relation")
                if target is None or target == item.concept_id:
                    continue
                typed_targets.add(target)
                seen.add((target, relation["type"]))
                outgoing[item.concept_id].append(Link(item.concept_id, target, relation["type"]))
            linked_targets: set[str] = set()
            for raw in item.links:
                if is_external(raw.target):
                    external += 1
                    continue
                target = self._resolve(item.rel_path, raw.target, raw.line, "broken-link")
                if target is None or item.concept_id is None or target == item.concept_id:
                    continue
                linked_targets.add(target)
                if target not in typed_targets and (target, UNTYPED_LINK) not in seen:
                    seen.add((target, UNTYPED_LINK))
                    outgoing[item.concept_id].append(Link(item.concept_id, target, UNTYPED_LINK, raw.text))
            for target in sorted(typed_targets - linked_targets):
                self.issue(
                    "warning",
                    "relation-not-linked",
                    item.rel_path,
                    f"{RELATIONS_KEY} target '{target}' is not linked in the body",
                )
        for links in outgoing.values():
            for link in links:
                incoming[link.target].append(link)
        return dict(outgoing), dict(incoming), external

    def check_index_listing(self) -> None:
        """A concept in a directory that has an index.md should be listed there."""
        for concept in self.concepts.values():
            directory = concept.rel_path.rpartition("/")[0]
            listed = self.listed_in_index.get(directory)
            if listed is not None and concept.rel_path not in listed:
                index_path = f"{directory}/index.md" if directory else "index.md"
                self.issue("warning", "not-in-index", concept.rel_path, f"not listed in {index_path}")


def _str_or_none(value: Any) -> str | None:
    return None if value is None else str(value)


def load_index(root: str | Path | None = None) -> OkfIndex:
    """Read and validate the bundle at root (default: $OKF_ROOT or <repo>/knowledge).

    Raises FileNotFoundError if the root is not a directory; everything else is an issue.
    """
    root_path = resolve_root(root)
    if not root_path.is_dir():
        raise FileNotFoundError(f"OKF bundle root not found: {root_path}")
    builder = _Builder(root_path)
    builder.scan()
    if "" not in builder.listed_in_index:
        builder.issue("info", "missing-index", "index.md", "bundle has no root index.md")
    outgoing, incoming, external = builder.link()
    builder.check_index_listing()
    index = OkfIndex(
        root=root_path,
        bundle=replace(builder.bundle, updated=builder.root_log_updated),
        concepts=builder.concepts,
        outgoing=outgoing,
        incoming=incoming,
        issues=sorted(builder.issues, key=lambda i: (("error", "warning", "info").index(i.severity), i.path, i.line or 0)),
        external_links=external,
    )
    for issue in index.issues:
        logger.log(_LOG_LEVEL[issue.severity], "okf: %s", issue)
    counts = Counter(i.severity for i in index.issues)
    logger.info(
        "okf: loaded %d concepts from %s (%d errors, %d warnings)",
        len(index.concepts),
        root_path,
        counts["error"],
        counts["warning"],
    )
    return index


_cache: dict[Path, OkfIndex] = {}
_cache_lock = threading.Lock()


def get_index(root: str | Path | None = None, *, reload: bool = False) -> OkfIndex:
    """Cached load_index: the bundle is read once per process and root (reload=True rereads)."""
    root_path = resolve_root(root)
    with _cache_lock:
        if reload or root_path not in _cache:
            _cache[root_path] = load_index(root_path)
        return _cache[root_path]
