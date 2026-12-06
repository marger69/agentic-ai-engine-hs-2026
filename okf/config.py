"""Where the OKF bundle lives."""

import os
from pathlib import Path

ENV_VAR = "OKF_ROOT"
# knowledge/ next to this package: works from any working directory and in the
# Docker image (/app/knowledge), without depending on where the process starts.
DEFAULT_ROOT = Path(__file__).resolve().parent.parent / "knowledge"


def resolve_root(root: str | Path | None = None) -> Path:
    """Return the bundle root: the argument, else $OKF_ROOT, else <repo>/knowledge.

    A relative path is resolved against the current working directory.
    """
    value = root if root is not None else os.getenv(ENV_VAR)
    if value is None or str(value).strip() == "":
        return DEFAULT_ROOT
    return Path(value).expanduser().resolve()
