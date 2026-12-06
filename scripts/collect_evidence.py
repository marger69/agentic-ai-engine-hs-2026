"""Collect evidence from the running app for docs/evidence/ (A1, A6, A7, A8, A9).

    python scripts/collect_evidence.py [--server-log PATH] [--out docs/evidence/run-YYYY-MM-DD.md]

Drives the app at http://localhost:8000 over the same WebSocket as the browser UI:

1. Session 1 (Summarizer): upload docs/okf_scenarios/paper-beispiel.txt, "Fasse das zusammen."
   Then: list the session's artifacts via the API and the matching objects in the GCS bucket.
2. Session 1: "Ich möchte Zusammenfassungen immer als drei Bullet Points. Merk dir das."
3. Close the connection, poll /api/v1/memories until the Memory Bank shows the fact.
4. Session 2 (new connection = new session, like a page reload): "Was weisst du über mich?",
   then the meeting minutes without any format request.

With --server-log, the app's log lines from this run (tool calls, session state, memory,
artifacts) are added. Project and bucket names are masked in the output.

Costs and side effects: about 6 model requests, Memory Bank generation, and one fact stored in
the real Memory Bank under USER_ID (shared by all users of this app, see README). The uploaded
paper is a self-written sample text.
"""

import argparse
import asyncio
import base64
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import websockets  # noqa: E402

from app import config  # noqa: E402

BASE = "http://localhost:8000"
WS_URL = "ws://localhost:8000/api/v1/ws/chat"
AGENT = "summaryzer_agent"
SAMPLES = ROOT / "docs" / "okf_scenarios"
PREFERENCE = "Ich möchte Zusammenfassungen immer als drei Bullet Points. Merk dir das."
OKF_CALL = re.compile(r"\] okf_(search|read|related) ")


def mask(text: str) -> str:
    """Hide project ID, project number and bucket name."""
    for secret, label in (
        (config.GOOGLE_CLOUD_PROJECT, "<PROJECT_ID>"),
        (config.ARTIFACT_BUCKET, "<ARTIFACT_BUCKET>"),
    ):
        if secret:
            text = text.replace(secret, label)
    return re.sub(r"projects/\d+/", "projects/<PROJECT_NUMBER>/", text)


def get_json(path: str, **params: str) -> dict:
    """GET an app API route and return its JSON."""
    url = f"{BASE}{path}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(url, timeout=60) as response:
        return json.load(response)


class Chat:
    """One WebSocket connection to the app: one session, like one browser tab."""

    def __init__(self) -> None:
        self.ws = None
        self.session_id = ""

    async def __aenter__(self) -> "Chat":
        self.ws = await websockets.connect(WS_URL, max_size=None)
        await self._until("agent_ready")
        await self.ws.send(json.dumps({"action": "select_agent", "agent_id": AGENT}))
        ready = await self._until("agent_ready")
        self.session_id = ready["session_id"]
        return self

    async def __aexit__(self, *exc) -> None:
        await self.ws.close()

    async def _until(self, wanted: str) -> dict:
        while True:
            data = json.loads(await asyncio.wait_for(self.ws.recv(), timeout=300))
            if data.get("type") == "error":
                raise RuntimeError(data.get("content"))
            if data.get("type") == wanted:
                return data

    async def ask(self, text: str, upload: Path | None = None) -> tuple[str, float]:
        """Send one message (optionally with a file); return the final answer and the seconds."""
        payload: dict = {"action": "message", "message": text, "ui_language": "de"}
        if upload:
            payload["files"] = [{
                "name": upload.name,
                "mime": "text/plain",
                "data": base64.b64encode(upload.read_bytes()).decode(),
            }]
        start = time.perf_counter()
        await self.ws.send(json.dumps(payload))
        answer = ""
        while True:
            data = json.loads(await asyncio.wait_for(self.ws.recv(), timeout=300))
            if data.get("type") == "error":
                raise RuntimeError(data.get("content"))
            if data.get("type") == "final" and data.get("content"):
                answer = data["content"]
            if data.get("type") == "done":
                return answer, time.perf_counter() - start


def gcs_objects(session_id: str) -> list[str]:
    """Objects of this session in the artifact bucket (name, size); empty if not on GCS."""
    if config.ARTIFACT_SERVICE != "gcs" or not config.ARTIFACT_BUCKET:
        return []
    from google.cloud import storage

    prefix = f"{AGENT}_app/{config.USER_ID}/{session_id}/"
    client = storage.Client(project=config.GOOGLE_CLOUD_PROJECT)
    return [f"gs://{blob.bucket.name}/{blob.name}  ({blob.size} bytes, {blob.content_type})"
            for blob in client.list_blobs(config.ARTIFACT_BUCKET, prefix=prefix)]


def wait_for_memory(timeout: int = 240) -> tuple[list[dict], float]:
    """Poll the memories API until at least one memory exists; return them and the seconds."""
    start = time.perf_counter()
    while time.perf_counter() - start < timeout:
        memories = get_json("/api/v1/memories", agent_id=AGENT).get("memories", [])
        if memories:
            return memories, time.perf_counter() - start
        time.sleep(10)
    return [], time.perf_counter() - start


def log_lines(path: Path, offset: int, session_ids: list[str]) -> list[str]:
    """Log lines of this run (after byte ``offset``): lines naming one of its sessions, plus
    the ``okf_*`` tool lines, which carry no session ID. A browser tab open at the same time
    can therefore only add ``okf_*`` lines; its own session lines are left out."""
    with path.open("rb") as file:
        file.seek(offset)
        text = file.read().decode("utf-8", errors="replace")
    return [line.rstrip() for line in text.splitlines()
            if OKF_CALL.search(line) or any(session_id in line for session_id in session_ids)]


def block(text: str) -> str:
    return f"```\n{mask(text).strip()}\n```"


async def run(server_log: Path | None) -> str:
    """Run the scenario and return the evidence as Markdown."""
    log_offset = server_log.stat().st_size if server_log else 0
    started = datetime.now(timezone.utc)
    out = [
        f"# Evidence run {started:%Y-%m-%d %H:%M} UTC",
        "",
        f"Generated by `scripts/collect_evidence.py` against the running app; model "
        f"`{config.DEFAULT_LLM_MODEL}`, `SESSION_BACKEND={config.SESSION_BACKEND}`, "
        f"`ARTIFACT_SERVICE={config.ARTIFACT_SERVICE}`, user `{config.USER_ID}`.",
        "",
    ]
    before = get_json("/api/v1/memories", agent_id=AGENT).get("memories", [])
    out += [f"Memory Bank before the run: {len(before)} memories for `{AGENT}_app`.", ""]

    async with Chat() as chat:
        first_session = chat.session_id
        answer, seconds = await chat.ask("Fasse das zusammen.", upload=SAMPLES / "paper-beispiel.txt")
        out += [
            "## 1. Upload and summary (A1, A9 scenario 1)",
            "",
            f"Session 1 `{first_session}`; upload `paper-beispiel.txt` with \"Fasse das zusammen.\" "
            f"({seconds:.0f} s).",
            "",
            block(answer),
            "",
            "## 2. Artifact stored (A8)",
            "",
            "`GET /api/v1/artifacts` for this session:",
            "",
            block(json.dumps(get_json("/api/v1/artifacts", agent_id=AGENT, session_id=first_session))),
            "",
        ]
        objects = gcs_objects(first_session)
        if objects:
            out += ["Objects in the bucket (`google-cloud-storage`, listed after the upload):", "",
                    block("\n".join(objects)), ""]
        answer, seconds = await chat.ask(PREFERENCE)
        out += ["## 3. Memory across sessions (A7)", "", f"Session 1: \"{PREFERENCE}\" ({seconds:.0f} s)",
                "", block(answer), ""]

    memories, waited = wait_for_memory()
    out += [f"Connection closed. `GET /api/v1/memories` after {waited:.0f} s:", "",
            block(json.dumps({"memories": memories}, ensure_ascii=False, indent=2)), ""]

    async with Chat() as chat:
        second_session = chat.session_id
        answer, seconds = await chat.ask("Was weisst du über mich?")
        out += [f"Session 2 `{second_session}` (new connection, new session): "
                f"\"Was weisst du über mich?\" ({seconds:.0f} s)", "", block(answer), ""]
        minutes = (SAMPLES / "protokoll-beispiel.txt").read_text(encoding="utf-8")
        answer, seconds = await chat.ask(minutes + "\n\nBitte zusammenfassen.")
        out += ["Session 2: meeting minutes from `protokoll-beispiel.txt` with \"Bitte zusammenfassen.\", "
                f"no format requested ({seconds:.0f} s). Expected: three bullet points from the "
                "remembered preference.", "", block(answer), ""]

    if server_log:
        out += ["## 4. Server log of this run (A6 session state, A9 tool order)", "",
                "Only lines naming this run's two sessions, plus the `okf_*` tool lines.", "",
                block("\n".join(log_lines(server_log, log_offset, [first_session, second_session]))), ""]
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--server-log", type=Path, help="file the running app logs to")
    parser.add_argument("--out", type=Path,
                        default=ROOT / "docs" / "evidence" / f"run-{datetime.now():%Y-%m-%d}.md")
    args = parser.parse_args()
    report = asyncio.run(run(args.server_log))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report, encoding="utf-8")
    print(f"written: {os.path.relpath(args.out, ROOT)}")


if __name__ == "__main__":
    main()
