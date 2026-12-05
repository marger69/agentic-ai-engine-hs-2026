"""Make the agent modules importable and keep tests offline (no real LLM, no keys)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
