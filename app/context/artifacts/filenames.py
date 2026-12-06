"""Safe artifact filenames: only ``[A-Za-z0-9._-]`` and an optional ``user:`` prefix."""

import re

# Prefix that puts an artifact into the user scope (all sessions of the user), see
# google/adk/artifacts/gcs_artifact_service.py `_file_has_user_namespace`.
USER_PREFIX = "user:"

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")
MAX_FILENAME_LENGTH = 100


def sanitize_filename(name: str, extension: str | None = None) -> str:
    """Return a safe filename without directories or scope prefix.

    Unsafe characters become ``_``. With *extension* (e.g. ``"pdf"``) that extension is
    enforced and replaces any existing one; without it the existing one is kept.
    """
    name = str(name).replace("\\", "/").rsplit("/", 1)[-1]
    if name.lower().startswith(USER_PREFIX):
        name = name[len(USER_PREFIX):]
    stem, dot, suffix = name.rpartition(".")
    if not dot:
        stem, suffix = name, ""
    if extension is not None:
        suffix = extension
    suffix = _UNSAFE.sub("", suffix.lstrip(".")).lower()
    stem = _UNSAFE.sub("_", stem).strip("._-") or "document"
    stem = stem[: MAX_FILENAME_LENGTH - len(suffix) - 1]
    return f"{stem}.{suffix}" if suffix else stem


def scoped_filename(filename: str, scope: str) -> str:
    """Add the ``user:`` prefix for ``scope == "user"``; ``"session"`` keeps the name."""
    if scope == "user":
        return USER_PREFIX + filename
    if scope == "session":
        return filename
    raise ValueError("scope must be 'session' or 'user'.")


def display_filename(filename: str) -> str:
    """The filename without the ``user:`` prefix (for downloads and the UI)."""
    return filename[len(USER_PREFIX):] if filename.startswith(USER_PREFIX) else filename
