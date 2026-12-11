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


CORPUS = "projects/p/locations/l/ragCorpora/1"


@pytest.fixture
def corpus_calls(monkeypatch) -> list[str]:
    """Replace corpus lookup and creation with recorders and give every test a fresh handler.

    The lookup finds an existing corpus; tests that need "no corpus yet" patch _find_corpus.
    """
    calls: list[str] = []

    def fake_find() -> str:
        calls.append("find")
        return CORPUS

    def fake_create() -> str:
        calls.append("create")
        return CORPUS

    monkeypatch.setattr(rag_module, "_find_corpus", fake_find)
    monkeypatch.setattr(rag_module, "_create_corpus", fake_create)
    monkeypatch.setattr("app.api.v1.agent_router.rag_engine_handler", RagEngineHandler())
    return calls


def test_flag_is_off_by_default():
    """Fresh interpreter without RAG_ENABLED, so reloading config cannot affect other tests.

    load_dotenv is stubbed: the default in code is tested, not the developer's local .env.
    """
    env = {k: v for k, v in os.environ.items() if k != "RAG_ENABLED"}
    code = (
        "import sys, types; stub = types.ModuleType('dotenv'); stub.load_dotenv = lambda *a, **k: None; "
        "sys.modules['dotenv'] = stub; from app import config; print(config.RAG_ENABLED)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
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
    assert response.json() == {"files": [{"name": "f1"}], "corpus": CORPUS}
    assert corpus_calls == ["find"]


def test_listing_never_creates_a_corpus(monkeypatch, corpus_calls):
    """Opening the sidebar tab must not start a billed Spanner instance."""
    monkeypatch.setattr(config, "RAG_ENABLED", True)
    monkeypatch.setattr(rag_module, "_find_corpus", lambda: corpus_calls.append("find"))
    with TestClient(create_app()) as client:
        response = client.get("/api/v1/rag/files")
        client.get("/api/v1/rag/files")
    assert response.status_code == 200
    assert response.json()["corpus"] is None and response.json()["files"] == []
    assert corpus_calls == ["find", "find"]  # looked up again (an import may have created it)


def test_import_creates_the_corpus_when_none_exists(monkeypatch, corpus_calls):
    monkeypatch.setattr(config, "RAG_ENABLED", True)
    monkeypatch.setattr(rag_module, "_find_corpus", lambda: corpus_calls.append("find"))
    monkeypatch.setattr(RagEngineHandler, "_import_files_sync", lambda self, uris: {"status": "ok", "imported_count": len(uris)})
    with TestClient(create_app()) as client:
        response = client.post("/api/v1/rag/import", json={"gcs_uris": ["gs://b/a.md"]})
    assert response.json() == {"status": "ok", "imported_count": 1}
    assert corpus_calls == ["find", "create"]
