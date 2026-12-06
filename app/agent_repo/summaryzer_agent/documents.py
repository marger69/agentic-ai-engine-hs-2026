"""Validate an uploaded document and extract its text.

Storing the original file is the caller's job (see ``extract_upload``).
"""

import base64
import binascii
from pathlib import PurePath

import structlog

from app.context.artifacts.pdf_text import pdf_to_text

logger = structlog.get_logger(__name__)

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TEXT_CHARS = 200_000
MAX_PDF_PAGES = 50
SUPPORTED_EXTENSIONS = {".txt", ".md", ".pdf"}


def extract_document(raw_files: object) -> list[dict]:
    """Validate a single base64-encoded upload and return a text-only part."""
    parts, _ = extract_upload(raw_files)
    return parts


def extract_upload(raw_files: object) -> tuple[list[dict], dict]:
    """Like ``extract_document``, plus the original file ``{"name", "data"}`` for storage."""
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
        text = pdf_to_text(data, max_pages=MAX_PDF_PAGES, max_chars=MAX_TEXT_CHARS)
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
    return [{"name": name, "mime": "text/plain", "data": text.encode("utf-8")}], {"name": name, "data": data}
