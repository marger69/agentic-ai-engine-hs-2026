"""Read-only view of the OKF knowledge base (knowledge/) for the chat sidebar – v1.

The same bundle the agents read with okf_search / okf_read (app/context/knowledge), so the
user sees exactly the team rules the Summarizer cites.
"""

import re

from fastapi import APIRouter, HTTPException, Query

from okf import Concept, OkfIndex, get_index

knowledge_router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])

_FIRST_HEADING = re.compile(r"^#\s+(.+?)\s*$", re.MULTILINE)


def _area_title(index: OkfIndex, area: str) -> str:
    """First heading of the area's index.md, else the directory name."""
    if not area:
        return index.bundle.title or "Wissensbasis"
    try:
        text = (index.root / area / "index.md").read_text(encoding="utf-8")
    except OSError:
        return area
    match = _FIRST_HEADING.search(text)
    return match.group(1) if match else area


def _summary(concept: Concept) -> dict:
    return {
        "id": concept.id,
        "title": concept.title,
        "description": concept.description,
        "type": concept.type,
        "tags": list(concept.tags),
        "status": concept.status,
        "version": concept.version,
    }


@knowledge_router.get("")
async def get_knowledge() -> dict:
    """All concepts of the bundle, grouped by area (top-level directory)."""
    try:
        index = get_index()
    except FileNotFoundError as exc:
        return {"bundle": None, "areas": [], "error": str(exc)}
    areas: dict[str, list[dict]] = {}
    for concept in sorted(index.concepts.values(), key=lambda c: (c.id.rpartition("/")[0], c.title.casefold())):
        areas.setdefault(concept.id.partition("/")[0] if "/" in concept.id else "", []).append(_summary(concept))
    return {
        "bundle": {
            "title": index.bundle.title,
            "description": index.bundle.description,
            "updated": index.bundle.updated,
        },
        "areas": [
            {"id": area, "title": _area_title(index, area), "concepts": concepts}
            for area, concepts in sorted(areas.items())
        ],
    }


@knowledge_router.get("/doc")
async def get_knowledge_doc(doc_id: str = Query(..., description="Concept ID, e.g. criteria/faithfulness")) -> dict:
    """One concept with its Markdown body and the concepts it links to."""
    try:
        index = get_index()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    concept = index.get(doc_id)
    if concept is None:
        raise HTTPException(status_code=404, detail=f"Unknown concept: {doc_id}")
    related = []
    for link in index.outgoing.get(concept.id, []):
        target = index.concepts.get(link.target)
        if target is not None and all(r["id"] != target.id for r in related):
            related.append({"id": target.id, "title": target.title, "link_type": link.link_type})
    return {**_summary(concept), "path": concept.rel_path, "body": concept.body.strip(), "related": related}
