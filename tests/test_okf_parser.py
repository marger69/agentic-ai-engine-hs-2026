"""OKF parser: YAML 1.2 frontmatter and Markdown link extraction (no LLM, no files)."""

import pytest

from okf.parser import FrontmatterError, extract_links, is_external, split_frontmatter


def test_frontmatter_and_body_are_split_with_the_body_start_line():
    fm, body, line = split_frontmatter("---\ntype: Guideline\ntitle: T\n---\n# Ziel\nText\n")

    assert fm == {"type": "Guideline", "title": "T"}
    assert body == "# Ziel\nText\n"
    assert line == 5  # ---, 2 YAML lines, --- -> body starts on line 5


def test_file_without_frontmatter_returns_none():
    fm, body, line = split_frontmatter("# Nur Text\n")

    assert fm is None and body == "# Nur Text\n" and line == 1


def test_bom_and_windows_line_endings_are_accepted():
    fm, body, _ = split_frontmatter("﻿---\r\ntype: X\r\n---\r\nText\r\n")

    assert fm == {"type": "X"} and body == "Text\n"


def test_yaml_1_2_keeps_yes_and_on_as_strings_and_dates_become_iso_strings():
    fm, _, _ = split_frontmatter("---\ntype: X\na: yes\nb: on\nc: 2026-12-06\nd: '0.3'\n---\n")

    assert fm["a"] == "yes" and fm["b"] == "on"  # YAML 1.1 (PyYAML) would make these True
    assert fm["c"] == "2026-12-06"
    assert fm["d"] == "0.3"


def test_duplicate_key_is_an_error_with_the_file_line():
    with pytest.raises(FrontmatterError, match=r"line 3.*duplicate key \"title\""):
        split_frontmatter("---\ntitle: A\ntitle: B\n---\n")


@pytest.mark.parametrize(
    "text, message",
    [
        ("---\ntype: X\nText ohne Ende\n", "not closed"),
        ("---\n- a\n- b\n---\n", "must be a YAML mapping"),
        ("---\ntype: [unclosed\n---\n", "invalid YAML"),
    ],
)
def test_broken_frontmatter_raises(text, message):
    with pytest.raises(FrontmatterError, match=message):
        split_frontmatter(text)


def test_empty_frontmatter_is_an_empty_mapping():
    fm, _, _ = split_frontmatter("---\n---\nText\n")

    assert fm == {}


def test_inline_and_reference_links_are_found_with_line_numbers():
    body = (
        "Siehe [Alpha](alpha.md) und [Beta](<beta file.md> \"Titel\").\n"
        "Anker [Teil](../x/gamma.md#abschnitt), Leerzeichen [D](delta%20doc.md).\n"
        "[ref]: /root/epsilon.md\n"
    )
    links = extract_links(body, first_line=10)

    assert [(link.text, link.target, link.line) for link in links] == [
        ("Alpha", "alpha.md", 10),
        ("Beta", "beta file.md", 10),
        ("Teil", "../x/gamma.md", 11),
        ("D", "delta doc.md", 11),
        ("ref", "/root/epsilon.md", 12),
    ]


def test_code_images_footnotes_and_pure_anchors_are_not_links():
    body = (
        "```markdown\n[im Block](block.md)\n```\n"
        "~~~\n[auch](tilde.md)\n~~~\n"
        "Inline `[code](inline.md)` und ![Bild](bild.png).\n"
        "Fussnote[^quelle] und [Anker](#oben).\n"
        "[^quelle]: Eine Erklärung.\n"
        "Danach [echt](echt.md).\n"
    )

    assert [link.target for link in extract_links(body)] == ["echt.md"]


@pytest.mark.parametrize(
    "target, external",
    [("https://example.org", True), ("mailto:a@example.org", True), ("../a.md", False), ("/a.md", False)],
)
def test_external_targets_are_recognized_by_their_scheme(target, external):
    assert is_external(target) is external
