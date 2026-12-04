"""Validate and extract text from documents without storing uploaded files."""

import base64
import binascii
from io import BytesIO
from pathlib import PurePath

import structlog
from pypdf import PdfReader

logger = structlog.get_logger(__name__)

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TEXT_CHARS = 200_000
MAX_PDF_PAGES = 50
SUPPORTED_EXTENSIONS = {".txt", ".md", ".pdf"}


def extract_document(raw_files: object) -> list[dict]:
    """Validate a single base64-encoded upload and return a text-only part."""
    if not isinstance(raw_files, list) or len(raw_files) != 1:
        raise ValueError("Please upload exactly one TXT, MD, or PDF file.")
    file = raw_files[0]
    if not isinstance(file, dict):
        raise ValueError("Invalid file attachment.")
    name = file.get("name")
    encoded = file.get("data")
    if not isinstance(name, str) or not name or len(name) > 255:
        raise ValueError("Invalid file name.")
    extension = PurePath(name).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise ValueError("Unsupported file type. Use TXT, MD, or PDF.")
    if not isinstance(encoded, str):
        raise ValueError("Invalid file data.")
    if len(encoded) > 4 * ((MAX_FILE_BYTES + 2) // 3):
        raise ValueError("The file is too large. Maximum size is 2 MiB.")
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("Invalid file data.") from None
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("The file is too large. Maximum size is 2 MiB.")
    if not data:
        raise ValueError("The file is empty.")

    if extension == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise ValueError("The file is not a valid PDF.")
        try:
            reader = PdfReader(BytesIO(data), strict=True)
            if reader.is_encrypted:
                raise ValueError("Password-protected PDFs are not supported.")
            if len(reader.pages) > MAX_PDF_PAGES:
                raise ValueError("PDFs may contain at most 50 pages.")
            chunks = []
            total = 0
            for page in reader.pages:
                chunk = page.extract_text()
                total += len(chunk)
                if total > MAX_TEXT_CHARS:
                    raise ValueError("The document text exceeds 200,000 characters.")
                chunks.append(chunk)
            text = "\n".join(chunks)
        except ValueError:
            raise
        except Exception:
            logger.warning("PDF extraction failed", exc_info=True)
            raise ValueError("Could not read the PDF. Check that it is valid and unencrypted.") from None
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError("Text files must use UTF-8 encoding.") from None
        if "\x00" in text:
            raise ValueError("The file is not a valid text document.")
    if len(text) > MAX_TEXT_CHARS:
        raise ValueError("The document text exceeds 200,000 characters.")
    if not text.strip():
        raise ValueError("No readable text found. Scanned PDFs require OCR and are not supported.")
    return [{"name": "document", "mime": "text/plain", "data": text.encode("utf-8")}]
