"""OkfToolset: the four tools against the real knowledge base, and their ADK wiring (no LLM)."""

import asyncio
from pathlib import Path

import pytest

from app.context.knowledge import OkfToolset
from app.context.knowledge.okf_toolset import MAX_READ_CHARS, MIN_READ_CHARS, LinkType
from okf.index import RELATION_TYPES, UNTYPED_LINK

KNOWLEDGE = Path(__file__).resolve().parents[1] / "knowledge"


@pytest.fixture(scope="module")
def tools():
    return OkfToolset(root=KNOWLEDGE)


def ids(result):
    return [hit["doc_id"] for hit in result["results"]]


def assert_source(source):
    assert set(source) == {"doc_id", "path", "version"}
    assert source["path"] == source["doc_id"] + ".md" and source["version"]


# ── okf_search ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "query, kwargs, expected_first",
    [
        ("wissenschaftliches Paper Richtlinie", {}, "guidelines/scientific-paper"),
        ("Sitzungsprotokoll zusammenfassen", {"doc_type": "Guideline"}, "guidelines/meeting-minutes"),  # compound
        ("E-Mail Verlauf", {}, "guidelines/email-thread"),
        ("Vertragsklauseln Kündigungsfrist", {}, "guidelines/contract-terms"),
        ("halluzinationen", {}, "glossary/hallucination"),  # inflection
        ("tl;dr", {}, "formats/tldr"),
        ("Unterschied extraktive und abstraktive Zusammenfassung", {"doc_type": "GlossaryTerm"}, "glossary/abstractive-summary"),
    ],
)
def test_search_ranks_the_expected_document_first(tools, query, kwargs, expected_first):
    assert ids(tools.okf_search(query, **kwargs))[0] == expected_first


def test_both_terms_of_a_contrast_rank_above_everything_else(tools):
    assert set(ids(tools.okf_search("extraktiv abstraktiv", limit=2))) == {
        "glossary/extractive-summary",
        "glossary/abstractive-summary",
    }


def test_search_results_carry_score_snippet_and_source(tools):
    result = tools.okf_search("Meeting Protokoll", limit=3)

    assert result["status"] == "ok" and len(result["results"]) == 3
    scores = [hit["score"] for hit in result["results"]]
    assert scores == sorted(scores, reverse=True)
    for hit in result["results"]:
        assert hit["snippet"] and hit["type"] and hit["title"]
        assert_source(hit["source"])


def test_filters_by_type_and_tags(tools):
    criteria = tools.okf_search("Zusammenfassung", doc_type="criterion", limit=20)  # case-insensitive
    paper = tools.okf_search("", tags=["paper"])

    assert sorted(ids(criteria)) == ["criteria/clarity", "criteria/conciseness", "criteria/coverage", "criteria/faithfulness"]
    assert sorted(ids(paper)) == ["glossary/abstract", "guidelines/scientific-paper"]
    assert tools.okf_search("", tags=["paper", "guideline"])["total_matches"] == 1  # all tags must match


def test_limit_is_clamped(tools):
    assert len(tools.okf_search("Zusammenfassung", limit=0)["results"]) == 1
    assert len(tools.okf_search("Zusammenfassung", limit=500)["results"]) <= 20


def test_no_match_gives_a_hint_and_empty_request_an_error(tools):
    nothing = tools.okf_search("quantenphysik")

    assert nothing["status"] == "ok" and nothing["results"] == [] and "okf_overview" in nothing["hint"]
    assert tools.okf_search("  ")["status"] == "error"


def test_title_hit_beats_body_hit_and_more_terms_beat_one(tmp_path):
    def doc(name, title, body):
        (tmp_path / f"{name}.md").write_text(
            f"---\ntype: T\ntitle: {title}\ndescription: d\ntags: [x]\n---\n{body}\n", encoding="utf-8"
        )

    doc("in-title", "Protokoll", "Allgemeiner Text.")
    doc("in-body", "Anderes", "Hier steht Protokoll im Text.")
    doc("two-terms", "Notiz", "Protokoll und Aufgaben stehen hier.")
    doc("filler", "Leer", "Nichts Relevantes.")
    toolset = OkfToolset(root=tmp_path)

    assert ids(toolset.okf_search("Protokoll"))[0] == "in-title"
    assert ids(toolset.okf_search("Protokoll Aufgaben"))[0] == "two-terms"


# ── okf_read ─────────────────────────────────────────────────────────────


def test_read_returns_full_text_metadata_and_source(tools):
    result = tools.okf_read("guidelines/meeting-minutes")

    assert result["status"] == "ok" and result["truncated"] is False and "note" not in result
    assert result["content"].startswith("# Ziel") and len(result["content"]) == result["total_chars"]
    assert result["type"] == "Guideline" and result["doc_status"] == "draft" and "meeting" in result["tags"]
    assert ("formats/bullet-summary", "uses_format") in {(r["doc_id"], r["link_type"]) for r in result["related"]}
    assert_source(result["source"])


def test_read_truncates_at_a_line_break_with_a_note(tools):
    result = tools.okf_read("guidelines/meeting-minutes", max_chars=600)

    assert result["truncated"] is True
    assert len(result["content"]) <= 600 and result["total_chars"] > 600
    full = tools.okf_read("guidelines/meeting-minutes")["content"]
    assert full.startswith(result["content"]) and full[len(result["content"])] == "\n"  # cut at a line end
    assert f"showing {len(result['content'])} of {result['total_chars']}" in result["note"]
    assert str(MAX_READ_CHARS) in result["note"]


def test_read_clamps_max_chars(tools):
    assert len(tools.okf_read("criteria/faithfulness", max_chars=1)["content"]) <= MIN_READ_CHARS
    assert len(tools.okf_read("criteria/faithfulness", max_chars=1)["content"]) > 0


def test_read_lists_external_references(tools):
    references = tools.okf_read("criteria/faithfulness")["references"]

    assert references and references[0]["resource"].startswith("https://")


def test_unknown_doc_id_suggests_close_matches(tools):
    result = tools.okf_read("guidelines/meeting-minute")

    assert result["status"] == "error" and "source" not in result
    assert result["did_you_mean"][0] == "guidelines/meeting-minutes"


# ── okf_related ──────────────────────────────────────────────────────────


def test_related_returns_outgoing_and_incoming(tools):
    result = tools.okf_related("criteria/coverage")
    outgoing = {(r["doc_id"], r["link_type"]) for r in result["outgoing"]}
    incoming = {(r["doc_id"], r["link_type"]) for r in result["incoming"]}

    assert ("criteria/conciseness", "contrasts_with") in outgoing
    assert ("guidelines/meeting-minutes", "evaluated_by") in incoming
    assert ("formats/bullet-summary", "evaluated_by") in incoming
    assert_source(result["source"])
    for item in result["outgoing"] + result["incoming"]:
        assert_source(item["source"])


def test_related_filters_by_link_type(tools):
    result = tools.okf_related("guidelines/scientific-paper", link_type="uses_format")

    assert [r["doc_id"] for r in result["outgoing"]] == ["formats/structured-summary"]
    assert all(r["link_type"] == "uses_format" for r in result["incoming"])


def test_related_rejects_unknown_link_type_and_doc(tools):
    assert tools.okf_related("glossary/abstract", link_type="parent_of")["status"] == "error"
    assert tools.okf_related("glossary/nope")["status"] == "error"


def test_link_type_enum_matches_the_loader():
    assert set(LinkType.__args__) == RELATION_TYPES | {UNTYPED_LINK}


# ── okf_overview and failures ────────────────────────────────────────────


def test_overview_lists_all_documents_by_type(tools):
    result = tools.okf_overview()

    assert result["status"] == "ok" and result["total"] == 19 == len(result["documents"])
    assert result["types"] == {"Criterion": 4, "GlossaryTerm": 5, "Guideline": 6, "OutputFormat": 4}
    assert result["bundle"]["okf_version"] == "0.3"
    assert result["source"]["path"] == "index.md"
    for doc in result["documents"]:
        assert_source(doc["source"])


def test_missing_bundle_gives_an_error_status_not_an_exception(tmp_path):
    toolset = OkfToolset(root=tmp_path / "missing")

    for result in (toolset.okf_overview(), toolset.okf_search("x"), toolset.okf_read("a"), toolset.okf_related("a")):
        assert result["status"] == "error" and "not available" in result["message"]


# ── ADK wiring ───────────────────────────────────────────────────────────


def test_get_tools_applies_filter_and_prefix():
    all_tools = asyncio.run(OkfToolset().get_tools_with_prefix(None))
    filtered = asyncio.run(OkfToolset(tool_filter=["okf_search", "okf_read"], tool_name_prefix="kb").get_tools_with_prefix(None))

    assert [t.name for t in all_tools] == ["okf_overview", "okf_search", "okf_read", "okf_related"]
    assert [t.name for t in filtered] == ["kb_okf_search", "kb_okf_read"]


def test_declarations_describe_parameters_and_hide_self():
    tools = {t.name: t for t in asyncio.run(OkfToolset().get_tools(None))}
    search = tools["okf_search"]._get_declaration()
    related = tools["okf_related"]._get_declaration()
    search_schema = search.parameters_json_schema or search.parameters.model_dump(exclude_none=True)
    related_schema = related.parameters_json_schema or related.parameters.model_dump(exclude_none=True)

    assert "self" not in search_schema["properties"]
    assert search_schema["required"] == ["query"]
    assert all(p.get("description") for p in search_schema["properties"].values())
    assert "okf_read" in search.description  # docstring guides: search -> read
    assert "uses_format" in str(related_schema["properties"]["link_type"])
