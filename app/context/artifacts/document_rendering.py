"""Markdown → HTML → PDF with fpdf2 (pure Python, DejaVu fonts embedded for Unicode).

Raw HTML and images in the Markdown are not rendered: model output must not make the PDF
renderer load local files or URLs (fpdf2 `<img>` accepts both).
"""

from pathlib import Path

import markdown
from fpdf import FPDF, FontFace, TextStyle

FONT_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts"
_FONT = "DejaVu"
_MONO = "DejaVuMono"
_HEADING_COLOR = "#1f3a5f"

# Markdown patterns that could pull in raw HTML or images; everything else stays.
_REMOVED_INLINE_PATTERNS = ("html", "image_link", "image_reference", "short_image_ref")


def markdown_to_html(text: str) -> str:
    """Convert Markdown to HTML; raw HTML is escaped, images are left as plain text."""
    md = markdown.Markdown(extensions=["sane_lists", "fenced_code", "tables"])
    for name in _REMOVED_INLINE_PATTERNS:
        md.inlinePatterns.deregister(name, strict=False)
    md.preprocessors.deregister("html_block", strict=False)
    return md.convert(text)


def _no_images(src: str) -> str:
    raise ValueError("Images are not supported in saved PDF documents.")


def _tag_styles() -> dict[str, FontFace | TextStyle]:
    styles: dict[str, FontFace | TextStyle] = {
        "code": FontFace(family=_MONO),
        "pre": TextStyle(font_family=_MONO, t_margin=4),
        "blockquote": TextStyle(color="#555555", t_margin=3, b_margin=3, l_margin=8),
        "a": FontFace(color="#1a56a8", emphasis="UNDERLINE"),
    }
    for level, size in zip(("h1", "h2", "h3", "h4", "h5", "h6"), (20, 16, 13, 12, 11, 10)):
        styles[level] = TextStyle(color=_HEADING_COLOR, font_size_pt=size, t_margin=5, b_margin=1)
    return styles


def render_pdf(markdown_text: str, title: str | None = None) -> bytes:
    """Render Markdown (headings, paragraphs, lists, bold/italic, code, tables) as PDF bytes."""
    pdf = FPDF(format="A4")
    pdf.set_margins(20, 20, 20)
    pdf.set_auto_page_break(auto=True, margin=20)
    pdf.add_font(_FONT, "", FONT_DIR / "DejaVuSans.ttf")
    pdf.add_font(_FONT, "B", FONT_DIR / "DejaVuSans-Bold.ttf")
    pdf.add_font(_FONT, "I", FONT_DIR / "DejaVuSans-Oblique.ttf")
    pdf.add_font(_FONT, "BI", FONT_DIR / "DejaVuSans-BoldOblique.ttf")
    pdf.add_font(_MONO, "", FONT_DIR / "DejaVuSansMono.ttf")
    if title:
        pdf.set_title(title)
    pdf.set_creator("Agentic AI Engineering – save_document")
    pdf.add_page()
    pdf.set_font(_FONT, size=11)
    pdf.write_html(
        markdown_to_html(markdown_text),
        font_family=_FONT,
        tag_styles=_tag_styles(),
        image_map=_no_images,
        li_prefix_color=_HEADING_COLOR,
        warn_on_tags_not_matching=False,
    )
    return bytes(pdf.output())
