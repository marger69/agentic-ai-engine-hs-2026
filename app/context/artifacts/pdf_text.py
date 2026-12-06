"""Text extraction from PDF bytes with pypdf (used for uploads and load_document)."""

from io import BytesIO

import structlog
from pypdf import PdfReader

logger = structlog.get_logger(__name__)


def pdf_to_text(data: bytes, *, max_pages: int = 50, max_chars: int = 200_000) -> str:
    """Return the text of a PDF; ValueError if invalid, encrypted or too large."""
    if not data.startswith(b"%PDF-"):
        raise ValueError("The file is not a valid PDF.")
    try:
        reader = PdfReader(BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise ValueError("Password-protected PDFs are not supported.")
        if len(reader.pages) > max_pages:
            raise ValueError(f"PDFs may contain at most {max_pages} pages.")
        chunks = []
        total = 0
        for page in reader.pages:
            chunk = page.extract_text()
            total += len(chunk)
            if total > max_chars:
                raise ValueError(f"The document text exceeds {max_chars:,} characters.")
            chunks.append(chunk)
        return "\n".join(chunks)
    except ValueError:
        raise
    except Exception:
        logger.warning("PDF extraction failed", exc_info=True)
        raise ValueError("Could not read the PDF. Check that it is valid and unencrypted.") from None
