"""RAG Engine behind RAG_ENABLED: off by default, so no route can create a billed corpus.

No Google Cloud call is made: the corpus lookup is replaced by a function that records calls.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import config
from app.api.fastapi_app import create_app
from app.context.rag import rag_engine_handler as rag_module
from app.context.rag.rag_engine_handler import RagEngineHandler

ROUTES = [
    ("get", "/api/v1/rag/files", {}),
    ("post", "/api/v1/rag/import", {"json": {"gcs_uris": ["gs://bucket/doc.pdf"]}}),
    ("delete", "/api/v1/rag/files", {"params": {"file_name": "projects/p/ragFiles/1"}}),
]


@pytest.fixture
def corpus_calls(monkeypatch) -> list[str]:
    """Replace corpus provisioning with a recorder and give every test a fresh handler."""
    calls: list[str] = []

    def fake_get_or_create() -> str:
        calls.append("create")
        return "projects/p/locations/l/ragCorpora/1"

    monkeypatch.setattr(rag_module, "_get_or_create_corpus", fake_get_or_create)
    monkeypatch.setattr("app.api.v1.agent_router.rag_engine_handler", RagEngineHandler())
    return calls


def test_flag_is_off_by_default():
    """Fresh interpreter without RAG_ENABLED, so reloading config cannot affect other tests."""
    env = {k: v for k, v in os.environ.items() if k != "RAG_ENABLED"}
    result = subprocess.run(
        [sys.executable, "-c", "from app import config; print(config.RAG_ENABLED)"],
        cwd=Path(__file__).resolve().parents[1], env=env, capture_output=True, text=True, check=True,
    )
    assert result.stdout.strip().splitlines()[-1] == "False"


@pytest.mark.parametrize(("method", "path", "kwargs"), ROUTES)
def test_routes_return_404_when_disabled(monkeypatch, corpus_calls, method, path, kwargs):
    monkeypatch.setattr(config, "RAG_ENABLED", False)
    with TestClient(create_app()) as client:
        response = getattr(client, method)(path, **kwargs)
    assert response.status_code == 404
    assert "RAG_ENABLED" in response.json()["detail"]
    assert corpus_calls == []


def test_handler_never_provisions_when_disabled(monkeypatch, corpus_calls):
    monkeypatch.setattr(config, "RAG_ENABLED", False)
    handler = RagEngineHandler()
    assert handler.available is False
    assert handler.corpus_name is None
    assert corpus_calls == []


def test_routes_reach_handler_when_enabled(monkeypatch, corpus_calls):
    monkeypatch.setattr(config, "RAG_ENABLED", True)

    async def fake_list(self) -> list[dict]:
        return [{"name": "f1"}]

    monkeypatch.setattr(RagEngineHandler, "list_files", fake_list)
    with TestClient(create_app()) as client:
        response = client.get("/api/v1/rag/files")
    assert response.status_code == 200
    assert response.json() == {"files": [{"name": "f1"}]}
    assert corpus_calls == ["create"]
