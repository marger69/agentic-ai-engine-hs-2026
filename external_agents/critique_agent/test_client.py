"""Manual A2A client for the critique agent (one real evaluation = one LLM call).

Usage:
  python test_client.py                                   # built-in example, http://localhost:7860
  python test_client.py --url https://<space>.hf.space
  python test_client.py --original-file a.txt --summary-file b.txt
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import uuid
from pathlib import Path

import httpx
from a2a.client import ClientConfig, ClientFactory
from a2a.types import Message, Part, Role, Task, TextPart
from a2a.utils.artifact import get_artifact_text

EXAMPLE_ORIGINAL = (
    "On Monday, 40 mm of rain fell in Bern within six hours. The Aare rose by 30 cm, "
    "but stayed below the flood warning level. The city closed two riverside paths as a precaution."
)
EXAMPLE_SUMMARY = "Heavy rain in Bern flooded the old town and the Aare burst its banks."  # deliberately wrong


def build_request_text(original: str, summary: str) -> str:
    """The message format the critique agent expects."""
    return f"<ORIGINAL>\n{original}\n</ORIGINAL>\n<SUMMARY>\n{summary}\n</SUMMARY>"


async def evaluate(url: str, original: str, summary: str, timeout: float = 60.0) -> dict:
    """Send one evaluation request and return the evaluation JSON as a dict."""
    headers = {"X-API-Key": key} if (key := os.getenv("CRITIQUE_API_KEY")) else {}  # used from step 4 on
    async with httpx.AsyncClient(timeout=timeout, headers=headers) as http:
        client = await ClientFactory.connect(url, client_config=ClientConfig(httpx_client=http, streaming=False))
        message = Message(
            role=Role.user,
            message_id=uuid.uuid4().hex,
            parts=[Part(root=TextPart(text=build_request_text(original, summary)))],
        )
        task: Task | None = None
        async for event in client.send_message(message):
            if isinstance(event, tuple):
                task = event[0]
            else:
                raise RuntimeError("Agent answered with a message instead of a task")
        if task is None:
            raise RuntimeError("No task received")
        if task.status.state.value != "completed":
            raise RuntimeError(f"Task ended in state {task.status.state.value}")
        text = "".join(get_artifact_text(artifact, delimiter="") for artifact in task.artifacts or [])
        return json.loads(text)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default=os.getenv("CRITIQUE_AGENT_URL", "http://localhost:7860"))
    parser.add_argument("--original-file", type=Path)
    parser.add_argument("--summary-file", type=Path)
    args = parser.parse_args()
    original = args.original_file.read_text(encoding="utf-8") if args.original_file else EXAMPLE_ORIGINAL
    summary = args.summary_file.read_text(encoding="utf-8") if args.summary_file else EXAMPLE_SUMMARY
    result = asyncio.run(evaluate(args.url, original, summary))
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
