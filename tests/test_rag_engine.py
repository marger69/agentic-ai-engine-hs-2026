"""Vertex AI RAG Engine: rag_search tool, Summarizer wiring, sample corpus, import script, sidebar.

No Google Cloud call is made: the RAG client, the corpus lookup and Cloud Storage are fakes.
"""

import asyncio
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import config
from app.agent_repo.agent_registry import list_agents
from app.agent_repo.summaryzer_agent.prompt import RAG_EXTENSION, build_instruction
from app.context.rag import rag_engine_handler as rag_module
from app.context.rag import rag_tools
from app.context.rag.rag_engine_handler import RagEngineHandler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import rag_import_sample_corpus as importer  # noqa: E402

CORPUS = "projects/p/locations/europe-west3/ragCorpora/7"


def context(text, name="agb.md", score=0.8):
    return SimpleNamespace(text=text, source_display_name=name, source_uri=f"gs://b/rag-corpus/{name}", score=score)


class FakeRag:
    def __init__(self, contexts=None, error=None):
        self.contexts, self.error, self.calls = contexts or [], error, []

    def retrieve_contexts(self, *, vertex_rag_store, query):
        self.calls.append((vertex_rag_store, query))
        if self.error:
            raise self.error
        return SimpleNamespace(contexts=SimpleNamespace(contexts=self.contexts))


@pytest.fixture
def rag_on(monkeypatch):
    """RAG enabled, an existing corpus, and a fake RAG client."""
    monkeypatch.setattr(config, "RAG_ENABLED", True)
    handler = RagEngineHandler()
    monkeypatch.setattr(rag_tools, "rag_engine_handler", handler)
    monkeypatch.setattr(rag_module, "_find_corpus", lambda: CORPUS)
    monkeypatch.setattr(rag_module, "_create_corpus", lambda: pytest.fail("rag_search must not create a corpus"))
    fake = FakeRag([context("Kündigungsfrist drei Monate", score=0.91), context("Tageswerte ohne Einwilligung", "gw.md")])
    monkeypatch.setattr(rag_module, "_rag", lambda: fake)
    return fake


# ---- rag_search -----------------------------------------------------------------------------


def test_rag_search_returns_passages_with_sources(rag_on):
    result = asyncio.run(rag_tools.rag_search("Kündigung AGB", top_k=3))
    assert result["status"] == "ok"
    assert result["results"][0] == {
        "source": "agb.md", "source_uri": "gs://b/rag-corpus/agb.md", "score": 0.91, "text": "Kündigungsfrist drei Monate",
    }
    store, query = rag_on.calls[0]
    assert store.rag_resources[0].rag_corpus == CORPUS
    assert query.text == "Kündigung AGB" and query.similarity_top_k == 3


def test_rag_search_clamps_top_k_and_caps_chunk_length(rag_on):
    rag_on.contexts = [context("x" * 10_000)]
    result = asyncio.run(rag_tools.rag_search("x", top_k=99))
    assert rag_on.calls[0][1].similarity_top_k == rag_tools.MAX_TOP_K
    assert len(result["results"][0]["text"]) == rag_tools.MAX_CHUNK_CHARS


@pytest.mark.parametrize("query", ["", "   "])
def test_rag_search_rejects_empty_query(rag_on, query):
    assert asyncio.run(rag_tools.rag_search(query))["status"] == "error"
    assert rag_on.calls == []


def test_rag_search_reports_errors_instead_of_raising(rag_on):
    rag_on.error = RuntimeError("403 permission denied")
    result = asyncio.run(rag_tools.rag_search("AGB"))
    assert result["status"] == "error" and "403" in result["message"]


def test_rag_search_without_corpus_or_flag(monkeypatch, rag_on):
    monkeypatch.setattr(rag_module, "_find_corpus", lambda: None)
    assert asyncio.run(rag_tools.rag_search("AGB"))["message"] == "RAG corpus not available."
    monkeypatch.setattr(config, "RAG_ENABLED", False)
    assert "disabled" in asyncio.run(rag_tools.rag_search("AGB"))["message"]
    assert rag_on.calls == []


def test_rag_tools_only_with_flag(monkeypatch):
    monkeypatch.setattr(config, "RAG_ENABLED", False)
    assert rag_tools.rag_tools() == []
    monkeypatch.setattr(config, "RAG_ENABLED", True)
    assert [tool.name for tool in rag_tools.rag_tools()] == ["rag_search"]


# ---- Summarizer wiring ----------------------------------------------------------------------


def summarizer_in_subprocess(rag_enabled: str) -> dict:
    """Build the agent in a fresh interpreter: config is read once at import."""
    env = {**os.environ, "RAG_ENABLED": rag_enabled}
    code = (
        "import json; from app.agent_repo.summaryzer_agent import summaryzer_agent as a; "
        "names=[getattr(t,'name',None) or getattr(t,'__name__',type(t).__name__) for t in a.tools]; "
        "print('RESULT'+json.dumps({'tools': names, 'archive': '# Dokumentarchiv' in a.instruction}))"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, check=True)
    line = next(line for line in out.stdout.splitlines() if line.startswith("RESULT"))
    return json.loads(line[len("RESULT"):])


def test_summarizer_has_no_rag_tool_by_default():
    result = summarizer_in_subprocess("false")
    assert "rag_search" not in result["tools"] and result["archive"] is False


def test_summarizer_gets_rag_tool_and_prompt_with_flag():
    """No cloud call: building the agent does not look up the corpus."""
    result = summarizer_in_subprocess("true")
    assert "rag_search" in result["tools"] and result["archive"] is True


def test_prompt_section_only_when_enabled():
    assert RAG_EXTENSION not in build_instruction(rag_enabled=False)
    assert build_instruction(rag_enabled=True).endswith(RAG_EXTENSION)
    assert "{" not in RAG_EXTENSION  # ADK reads braces as session-state placeholders


def test_only_summarizer_shows_the_rag_tab():
    assert {a["id"]: a["has_rag"] for a in list_agents()} == {
        "greeting_agent": False,
        "summaryzer_agent": True,
        "summary_review_agent": False,  # its summarizer node may only use okf_search/okf_read
        "weather_risk_agent": False,
    }


# ---- sample corpus --------------------------------------------------------------------------


def test_sample_corpus_is_valid():
    files = importer.corpus_files()
    assert 8 <= len(files) <= 12
    assert (importer.CORPUS_DIR / "README.md").is_file()
    assert "README.md" not in [f.name for f in files]
    for path in files:
        text = path.read_text(encoding="utf-8")  # UTF-8 or UnicodeDecodeError
        words = len(text.split())
        assert 400 <= words <= 1500, f"{path.name}: {words} words"
        assert "Fiktives Beispieldokument" in text, path.name
        assert path.name in (importer.CORPUS_DIR / "README.md").read_text(encoding="utf-8")


# ---- import script --------------------------------------------------------------------------


class FakeHandler:
    def __init__(self, corpus=CORPUS, existing=()):
        self.corpus_name, self.existing, self.imported = corpus, list(existing), []

    async def list_files(self):
        return self.existing

    async def import_files(self, uris):
        self.imported.append(uris)
        self.corpus_name = self.corpus_name or CORPUS
        return {"status": "ok", "imported_count": len(uris)}

    async def upload_file(self, path, display_name):
        self.imported.append([display_name])
        self.corpus_name = self.corpus_name or CORPUS
        return {"status": "ok", "name": f"{CORPUS}/ragFiles/{display_name}"}


class FakeStorage:
    def __init__(self):
        self.uploaded = []

    def bucket(self, name):
        return SimpleNamespace(blob=lambda path: SimpleNamespace(
            upload_from_filename=lambda filename, content_type: self.uploaded.append(f"gs://{name}/{path}")))


def test_dry_run_makes_no_cloud_call(monkeypatch, capsys):
    monkeypatch.setattr(config, "RAG_ENABLED", True)
    handler, storage = FakeHandler(), FakeStorage()
    handler.list_files = lambda: pytest.fail("dry run must not list the corpus")
    assert importer.main(["--dry-run", "--bucket", "b"], handler=handler, storage_client=storage) == 0
    assert storage.uploaded == [] and handler.imported == []
    assert "gs://b/rag-corpus/agb-stromlieferung-privatkunden.md" in capsys.readouterr().out


def test_import_skips_files_already_in_the_corpus(monkeypatch):
    monkeypatch.setattr(config, "RAG_ENABLED", True)
    existing = [
        {"display_name": "agb-stromlieferung-privatkunden.md"},
        {"source_uri": "gs://b/rag-corpus/liefervertrag-meridian-auszug.md", "display_name": "x"},
    ]
    handler, storage = FakeHandler(existing=existing), FakeStorage()
    assert importer.main(["--bucket", "b"], handler=handler, storage_client=storage) == 0
    imported = handler.imported[0]
    assert len(imported) == len(importer.corpus_files()) - 2
    assert not any("agb-" in uri or "liefervertrag" in uri for uri in imported)
    assert storage.uploaded == imported

    # second run: everything is in the corpus now -> nothing uploaded or imported
    handler2, storage2 = FakeHandler(existing=[{"source_uri": uri} for uri in imported] + existing), FakeStorage()
    assert importer.main(["--bucket", "b"], handler=handler2, storage_client=storage2) == 0
    assert handler2.imported == [] and storage2.uploaded == []


def test_no_corpus_needs_explicit_create_flag(monkeypatch):
    monkeypatch.setattr(config, "RAG_ENABLED", True)
    handler, storage = FakeHandler(corpus=None), FakeStorage()
    assert importer.main(["--bucket", "b"], handler=handler, storage_client=storage) == 3
    assert handler.imported == [] and storage.uploaded == []
    assert importer.main(["--bucket", "b", "--create-corpus"], handler=handler, storage_client=storage) == 0
    assert len(handler.imported[0]) == len(importer.corpus_files())


def test_direct_upload_skips_storage_and_existing_files(monkeypatch):
    monkeypatch.setattr(config, "RAG_ENABLED", True)
    handler = FakeHandler(existing=[{"display_name": "agb-stromlieferung-privatkunden.md"}])
    storage = FakeStorage()
    assert importer.main(["--direct", "--bucket", "b"], handler=handler, storage_client=storage) == 0
    uploaded = [names[0] for names in handler.imported]
    assert storage.uploaded == []
    assert len(uploaded) == len(importer.corpus_files()) - 1
    assert "agb-stromlieferung-privatkunden.md" not in uploaded


def test_rag_client_uses_rag_location(monkeypatch):
    from app.context.rag import rag_engine_handler as handler_module

    seen = {}

    class FakeClient:
        def __init__(self, project, location):
            seen["location"] = location
            self.rag = object()

    monkeypatch.setattr(config, "RAG_LOCATION", "us-central1")
    monkeypatch.setattr(handler_module.agentplatform, "Client", FakeClient)
    handler_module._rag.cache_clear()
    try:
        handler_module._rag()
    finally:
        handler_module._rag.cache_clear()
    assert seen["location"] == "us-central1"


def test_import_refuses_without_flag(monkeypatch):
    monkeypatch.setattr(config, "RAG_ENABLED", False)
    assert importer.main(["--bucket", "b"], handler=FakeHandler(), storage_client=FakeStorage()) == 2


# ---- sidebar --------------------------------------------------------------------------------


def test_rag_tab_sits_directly_below_memory():
    html = (ROOT / "app" / "ui" / "chat.html").read_text(encoding="utf-8")
    tabs = re.findall(r'class="sidebar-nav-btn[^"]*" data-tab="(\w+)"', html)
    assert tabs[tabs.index("memory") + 1] == "rag"


@pytest.mark.parametrize("language", ["de", "en", "fr", "ja"])
def test_rag_notices_are_translated(language):
    sidebar = json.loads((ROOT / "app" / "ui" / "i18n" / "locales" / f"{language}.json").read_text(encoding="utf-8"))["sidebar"]
    assert "RAG_ENABLED=true" in sidebar["rag_disabled"]
    assert sidebar["rag_no_corpus"] and "{date}" in sidebar["rag_imported_at"]
