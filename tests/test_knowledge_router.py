"""Knowledge tab API: the OKF bundle (knowledge/) as the chat sidebar shows it."""

import pytest
from fastapi.testclient import TestClient

from app.agent_repo.agent_registry import list_agents
from app.api.fastapi_app import create_app
from okf import get_index


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app())


def test_list_groups_every_concept_by_area(client):
    data = client.get("/api/v1/knowledge").json()
    assert data["bundle"]["title"] == get_index().bundle.title
    ids = [c["id"] for area in data["areas"] for c in area["concepts"]]
    assert sorted(ids) == sorted(get_index().concepts)
    areas = {area["id"]: area for area in data["areas"]}
    assert {"criteria", "formats", "glossary", "guidelines"} <= set(areas)
    assert areas["criteria"]["title"] == "Bewertungskriterien des Critique-Agents"  # heading of criteria/index.md
    assert all(c["id"].startswith(area_id + "/") for area_id, area in areas.items() for c in area["concepts"])


def test_doc_returns_body_and_related_concepts(client):
    doc = client.get("/api/v1/knowledge/doc", params={"doc_id": "criteria/faithfulness"}).json()
    assert doc["path"] == "criteria/faithfulness.md"
    assert doc["body"].startswith("# Definition")
    assert {"id": "glossary/hallucination", "title": "Halluzination", "link_type": "relates_to"} in doc["related"]


def test_unknown_doc_is_404(client):
    assert client.get("/api/v1/knowledge/doc", params={"doc_id": "nope/missing"}).status_code == 404


def test_only_okf_agents_show_the_tab():
    flags = {a["id"]: a["has_knowledge"] for a in list_agents()}
    assert flags == {
        "greeting_agent": False,
        "summaryzer_agent": True,
        "summary_review_agent": True,
        "weather_risk_agent": False,
    }


def test_chat_page_versions_static_assets(client):
    """A changed chat.js gets a new URL, so no browser keeps the old one (the Knowledge tab lives there)."""
    html = client.get("/").text
    assert '/static/js/chat.js?v=' in html and 'src="/static/js/chat.js"' not in html
    assert client.get("/static/js/chat.js").headers["cache-control"] == "no-cache"
