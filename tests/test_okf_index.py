"""OKF index and validation: the real knowledge/ bundle and a deliberately broken test bundle."""

from pathlib import Path

import pytest

from okf import DEFAULT_ROOT, get_index, load_index, resolve_root
from okf.index import UNTYPED_LINK, _Builder
from okf.validate import main as validate_main

ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE = ROOT / "knowledge"
BROKEN = Path(__file__).resolve().parent / "fixtures" / "okf_bundle"


@pytest.fixture(scope="module")
def knowledge():
    return load_index(KNOWLEDGE)


@pytest.fixture(scope="module")
def broken():
    return load_index(BROKEN)


def codes(index, path=None):
    return sorted(i.code for i in index.issues if path is None or i.path == path)


# ── The real knowledge base ──────────────────────────────────────────────


def test_knowledge_bundle_is_valid(knowledge):
    assert knowledge.issues_of("error") == []
    assert knowledge.issues_of("warning") == []
    assert [(i.code, i.path) for i in knowledge.issues_of("info")] == [("not-a-concept", "README.md")]


def test_knowledge_bundle_has_all_document_types(knowledge):
    types = {}
    for concept in knowledge.concepts.values():
        types[concept.type] = types.get(concept.type, 0) + 1

    assert types == {"Guideline": 6, "Criterion": 4, "GlossaryTerm": 5, "OutputFormat": 4}
    assert knowledge.bundle.okf_version == "0.3" and knowledge.bundle.updated == "2026-12-06"


def test_every_concept_is_reachable_and_typed(knowledge):
    assert all(cid in knowledge.incoming for cid in knowledge.concepts)  # no orphans
    assert all(c.title and c.description and c.tags for c in knowledge.concepts.values())


def test_concept_id_is_the_path_without_md(knowledge):
    concept = knowledge.concepts["guidelines/scientific-paper"]

    assert concept.rel_path == "guidelines/scientific-paper.md"
    assert concept.source_ref() == {
        "doc_id": "guidelines/scientific-paper",
        "path": "guidelines/scientific-paper.md",
        "version": "2026-12-06 draft",
    }


@pytest.mark.parametrize(
    "doc_id", ["guidelines/scientific-paper", "/guidelines/scientific-paper.md", "Guidelines/Scientific-Paper", "guidelines\\scientific-paper"]
)
def test_lookup_tolerates_slash_suffix_case_and_backslash(knowledge, doc_id):
    assert knowledge.get(doc_id).id == "guidelines/scientific-paper"


def test_reserved_files_are_not_concepts(knowledge):
    assert not {"index", "log", "README", "guidelines/index"} & set(knowledge.concepts)


# ── Links in both directions ─────────────────────────────────────────────


def test_relations_are_typed_and_mirrored_as_incoming(knowledge):
    outgoing = {(link.target, link.link_type) for link in knowledge.outgoing["guidelines/scientific-paper"]}
    incoming = {(link.source, link.link_type) for link in knowledge.incoming["formats/structured-summary"]}

    assert ("formats/structured-summary", "uses_format") in outgoing
    assert ("criteria/faithfulness", "evaluated_by") in outgoing
    assert ("guidelines/scientific-paper", "uses_format") in incoming


def test_contrasts_with_runs_both_ways(knowledge):
    extractive = {(l.target, l.link_type) for l in knowledge.outgoing["glossary/extractive-summary"]}
    abstractive = {(l.target, l.link_type) for l in knowledge.outgoing["glossary/abstractive-summary"]}

    assert ("glossary/abstractive-summary", "contrasts_with") in extractive
    assert ("glossary/extractive-summary", "contrasts_with") in abstractive


def test_body_link_without_relation_is_links_to_and_not_duplicated(knowledge):
    links = knowledge.outgoing["glossary/extractive-summary"]
    to_hallucination = [l.link_type for l in links if l.target == "glossary/hallucination"]

    assert to_hallucination == [UNTYPED_LINK]  # linked twice in the body, one edge
    # A target with a relation is not repeated as links_to.
    assert [l.link_type for l in links if l.target == "glossary/abstractive-summary"] == ["contrasts_with"]


# ── The deliberately broken bundle (tests/fixtures/okf_bundle) ───────────


def test_broken_files_are_skipped_but_the_bundle_still_loads(broken):
    assert set(broken.concepts) == {"guides/alpha", "guides/beta", "formats/short", "broken/bad-fields"}


@pytest.mark.parametrize(
    "path, expected",
    [
        ("broken/no-type.md", ["missing-type"]),
        ("broken/bad-yaml.md", ["invalid-frontmatter"]),
        ("broken/unclosed.md", ["invalid-frontmatter"]),
        ("notes.md", ["not-a-concept"]),
        ("guides/beta.md", ["missing-recommended"]),
        ("guides/alpha.md", ["broken-link"]),
        (
            "broken/bad-fields.md",
            [
                "broken-relation",
                "invalid-field",  # generated without at
                "invalid-field",  # status: final
                "invalid-source",
                "link-outside-bundle",
                "relation-not-linked",
                "relation-not-linked",
                "stale",
                "unknown-field",
                "unknown-relation-type",
            ],
        ),
    ],
)
def test_validation_reports_each_problem(broken, path, expected):
    assert codes(broken, path) == expected


def test_severities_and_line_numbers(broken):
    by_code = {i.code: i for i in broken.issues}

    assert by_code["missing-type"].severity == "error"
    assert by_code["broken-link"].severity == "warning"  # OKF §10: consumers tolerate broken links
    assert by_code["broken-link"].line == 21 and "gone.md" in by_code["broken-link"].message
    assert by_code["not-a-concept"].severity == "info"
    assert "duplicate key" in next(i.message for i in broken.issues if i.path == "broken/bad-yaml.md")


def test_links_in_code_are_ignored_and_external_links_counted(broken):
    messages = " ".join(i.message for i in broken.issues)

    assert "missing-in-code" not in messages and "missing-inline" not in messages
    assert broken.external_links == 1


def test_root_relative_links_resolve_from_the_bundle_root(broken):
    assert ("guides/alpha", UNTYPED_LINK) in {(l.target, l.link_type) for l in broken.outgoing["formats/short"]}


def test_verification_counts_only_if_not_older_than_generation(broken):
    assert broken.concepts["guides/alpha"].verified_at == "2026-12-02"
    assert broken.concepts["guides/alpha"].version == "2026-12-01 stable verified 2026-12-02"
    assert broken.concepts["formats/short"].verified_at is None  # verified before generated


def test_concept_missing_from_its_directory_index_is_reported(tmp_path):
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "index.md").write_text("# D\n\n* [A](a.md) - A\n", encoding="utf-8")
    for name in ("a", "b"):
        (tmp_path / "d" / f"{name}.md").write_text(
            f"---\ntype: T\ntitle: {name}\ndescription: d\ntags: [t]\n---\nText\n", encoding="utf-8"
        )

    index = load_index(tmp_path)

    assert [(i.code, i.path) for i in index.issues_of("warning")] == [("not-in-index", "d/b.md")]
    assert ("missing-index", "index.md") in [(i.code, i.path) for i in index.issues]


def test_log_must_be_dated_and_newest_first(tmp_path):
    (tmp_path / "log.md").write_text("# 2026-01-01\n\nx\n\n# 2026-02-01\n\ny\n\n# Neu\n", encoding="utf-8")

    assert {"log-order", "log-heading"} <= set(codes(load_index(tmp_path)))


def test_ids_differing_only_in_case_are_duplicates(tmp_path):
    # Windows and macOS cannot hold both files; Linux (the Docker image) can.
    builder = _Builder(tmp_path)
    fm = {"type": "Guideline", "title": "T", "description": "d", "tags": ["t"]}
    builder._concept_file(tmp_path / "guides" / "Alpha.md", "guides/Alpha.md", fm, "Text", 1)
    builder._concept_file(tmp_path / "guides" / "alpha.md", "guides/alpha.md", fm, "Text", 1)

    assert list(builder.concepts) == ["guides/Alpha"]
    assert [(i.code, i.path) for i in builder.issues] == [("duplicate-id", "guides/alpha.md")]


# ── Root resolution, cache and CLI ───────────────────────────────────────


def test_root_comes_from_argument_then_env_then_default(monkeypatch):
    monkeypatch.delenv("OKF_ROOT", raising=False)
    assert resolve_root() == DEFAULT_ROOT == KNOWLEDGE

    monkeypatch.setenv("OKF_ROOT", str(BROKEN))
    assert resolve_root() == BROKEN
    assert resolve_root(KNOWLEDGE) == KNOWLEDGE


def test_missing_root_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_index(tmp_path / "missing")


def test_get_index_is_cached_until_reload():
    first = get_index(BROKEN)

    assert get_index(BROKEN) is first
    assert get_index(BROKEN, reload=True) is not first


def test_cli_exit_codes(capsys, tmp_path):
    assert validate_main([str(KNOWLEDGE)]) == 0
    assert "Concepts    19" in capsys.readouterr().out
    assert validate_main([str(BROKEN)]) == 1
    assert "Result: FAILED" in capsys.readouterr().out
    assert validate_main([str(tmp_path / "missing")]) == 2


def test_cli_strict_fails_on_warnings(tmp_path, capsys):
    (tmp_path / "a.md").write_text("---\ntype: T\n---\nText\n", encoding="utf-8")  # only warnings

    assert validate_main([str(tmp_path)]) == 0
    assert validate_main([str(tmp_path), "--strict"]) == 1
    capsys.readouterr()
