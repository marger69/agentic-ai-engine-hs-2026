"""Data classes of the OKF index: concepts, links, validation issues."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

Severity = Literal["error", "warning", "info"]


@dataclass(frozen=True)
class Issue:
    """One validation finding; path is relative to the bundle root."""

    severity: Severity
    code: str
    path: str
    message: str
    line: int | None = None

    def __str__(self) -> str:
        where = f"{self.path}:{self.line}" if self.line else self.path
        return f"{self.severity:<7} {where}  [{self.code}] {self.message}"


@dataclass(frozen=True)
class Link:
    """A directed edge between two concepts (concept IDs, not paths)."""

    source: str
    target: str
    link_type: str
    text: str = ""


@dataclass(frozen=True)
class BundleInfo:
    """Frontmatter of the root index.md (all optional per spec)."""

    okf_version: str | None = None
    title: str | None = None
    description: str | None = None
    license: str | None = None
    updated: str | None = None  # newest date heading of the root log.md


@dataclass
class Concept:
    """One OKF concept: a Markdown file whose frontmatter has a non-empty type."""

    id: str  # path relative to the bundle root, without .md (OKF v0.3 §3)
    path: Path
    rel_path: str
    type: str
    title: str
    description: str
    tags: tuple[str, ...]
    status: str | None
    generated_by: str | None
    generated_at: str | None
    verified: tuple[dict[str, Any], ...]
    frontmatter: dict[str, Any]
    body: str
    sources: tuple[dict[str, Any], ...] = field(default=())

    @property
    def verified_at(self) -> str | None:
        """Latest verification that is not older than the generation (spec §6)."""
        dates = [
            str(v["at"])
            for v in self.verified
            if v.get("at") and (self.generated_at is None or str(v["at"]) >= self.generated_at)
        ]
        return max(dates) if dates else None

    @property
    def version(self) -> str:
        """Own convention: generated.at + status (+ verified date), e.g. '2026-12-06 draft'."""
        parts = [self.generated_at or "undated", self.status or "no-status"]
        if self.verified_at:
            parts.append(f"verified {self.verified_at}")
        return " ".join(parts)

    def source_ref(self) -> dict[str, str]:
        """The citation block every tool result carries."""
        return {"doc_id": self.id, "path": self.rel_path, "version": self.version}
