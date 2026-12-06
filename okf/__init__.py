"""Read an Open Knowledge Format (OKF v0.3) bundle into an in-memory index.

Usage::

    from okf import get_index
    index = get_index()            # bundle from OKF_ROOT, default <repo>/knowledge
    concept = index.get("guidelines/scientific-paper")

Validate from the shell: ``python -m okf.validate knowledge/``.
"""

import logging

from okf.config import DEFAULT_ROOT, ENV_VAR, resolve_root
from okf.index import OkfIndex, get_index, load_index
from okf.model import BundleInfo, Concept, Issue, Link

# A library does not print on its own: without this, Python's last-resort handler would
# write every validation warning to stderr. The app's logging config still receives them.
logging.getLogger("okf").addHandler(logging.NullHandler())

__all__ = [
    "DEFAULT_ROOT",
    "ENV_VAR",
    "BundleInfo",
    "Concept",
    "Issue",
    "Link",
    "OkfIndex",
    "get_index",
    "load_index",
    "resolve_root",
]
