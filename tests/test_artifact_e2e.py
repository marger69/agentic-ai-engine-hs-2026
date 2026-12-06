"""End-to-end (Lecture 4): upload → summary + critique → saved as PDF → loaded in a new session.

Talks to the RUNNING app like the chat UI (WebSocket /api/v1/ws/chat, REST /api/v1/artifacts),
so the server's own configuration is tested: start it with ARTIFACT_SERVICE=gcs and
ARTIFACT_BUCKET in .env.

REAL LLM CALLS AND GCS (costs): skipped unless RUN_ARTIFACT_E2E=1. About 3–8 Gemini calls
(summaries, critique evaluations, summarizer with tools) and a few GCS operations. The objects
stay in the bucket (lifecycle deletes them after 30 days) so they can be inspected:

  & .\\.venv\\Scripts\\python.exe -m uvicorn agentic_ai_main:app --port 8000      # terminal 1
  $env:RUN_ARTIFACT_E2E="1"; & .\\.venv\\Scripts\\python.exe -m pytest tests/test_artifact_e2e.py -v -s --no-cov
  gcloud storage ls -r gs://<ARTIFACT_BUCKET>/
"""

from __future__ import annotations

import base64
import json
import os
import time
from io import BytesIO

import httpx
import pytest
from pypdf import PdfReader

pytestmark = pytest.mark.skipif(os.getenv("RUN_ARTIFACT_E2E") != "1",
                                reason="real LLM calls and GCS: set RUN_ARTIFACT_E2E=1 to run")

BASE_URL = os.getenv("E2E_BASE_URL", "http://localhost:8000")
WS_URL = BASE_URL.replace("http", "ws", 1) + "/api/v1/ws/chat"
TIMEOUT = 240

ORIGINAL = """# Unwetter in Bern

Am Montag fielen in Bern innerhalb von sechs Stunden 40 mm Regen. Die Aare stieg um 30 cm,
blieb aber unter der Hochwasser-Warnstufe. Die Stadt sperrte vorsorglich zwei Uferwege.
Für Dienstag erwartet MeteoSchweiz trockenes Wetter.
"""


class Chat:
    """The chat UI's protocol: select agent, send message, collect events until 'done'."""

    def __init__(self) -> None:
        from websockets.sync.client import connect

        self.ws = connect(WS_URL, open_timeout=30, max_size=None)
        self.session_id = self.receive()["session_id"]  # agent_ready of the default agent

    def receive(self) -> dict:
        return json.loads(self.ws.recv(timeout=TIMEOUT))

    def select(self, agent_id: str, new_session: bool = False) -> str:
        self.ws.send(json.dumps({"action": "select_agent", "agent_id": agent_id}))
        reply = self.receive()
        assert reply["type"] == "agent_ready", reply
        if new_session:
            self.ws.send(json.dumps({"action": "new_session"}))
            reply = self.receive()
            assert reply["type"] == "agent_ready", reply
        self.session_id = reply["session_id"]
        return self.session_id

    def send(self, message: str, files: list[dict] | None = None) -> str:
        self.ws.send(json.dumps({"action": "message", "message": message, "files": files or [],
                                 "ui_language": "de"}))
        finals = []
        while (reply := self.receive())["type"] != "done":
            assert reply["type"] != "error", reply
            if reply["type"] == "final":
                finals.append(reply["content"])
        assert finals, "no final answer"
        return finals[-1]

    def close(self) -> None:
        self.ws.close()


def artifacts(agent_id: str, session_id: str) -> list[str]:
    response = httpx.get(f"{BASE_URL}/api/v1/artifacts", params={"agent_id": agent_id, "session_id": session_id})
    response.raise_for_status()
    return response.json()["artifacts"]


def download(agent_id: str, session_id: str, filename: str) -> httpx.Response:
    response = httpx.get(f"{BASE_URL}/api/v1/artifacts/download",
                         params={"agent_id": agent_id, "session_id": session_id, "filename": filename})
    response.raise_for_status()
    return response


def test_upload_summarize_save_pdf_and_load_in_new_session():
    upload_name = f"e2e-bern-{time.strftime('%Y%m%d-%H%M%S')}.md"
    document = f"user:zusammenfassung-{upload_name.removesuffix('.md')}.pdf"
    chat = Chat()
    try:
        # 1. Summarizer + Critique: upload, summary, critique, save as PDF for later.
        session_a = chat.select("summary_review_agent")
        answer = chat.send(
            "Fasse in höchstens drei Sätzen zusammen und speichere es als PDF für später.",
            [{"name": upload_name, "mime": "text/markdown",
              "data": base64.b64encode(ORIGINAL.encode()).decode()}],
        )
        print(f"\n--- Summarizer + Critique (Session {session_a}) ---\n{answer}")
        assert "nicht evaluiert" not in answer, "critique agent not reachable"
        assert f"Gespeichert als **{document.removeprefix('user:')}** (Version 0)" in answer, answer

        # 2. Artifacts tab of session A: the upload (session) and the saved PDF (user scope).
        listed = artifacts("summary_review_agent", session_a)
        print("Artifacts A:", listed)
        assert upload_name in listed and document in listed
        assert download("summary_review_agent", session_a, upload_name).text == ORIGINAL
        pdf = download("summary_review_agent", session_a, document)
        assert pdf.headers["content-type"] == "application/pdf"
        pdf_text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
        assert "Anhang: Bewertung" in pdf_text and "/10" in pdf_text

        # 3. Other agent, new session: list and load the PDF, then work with it.
        session_b = chat.select("summaryzer_agent", new_session=True)
        assert session_b != session_a
        assert document in artifacts("summaryzer_agent", session_b)
        reply = chat.send(f"Lade meine gespeicherte Zusammenfassung {document.removeprefix('user:')} "
                          "und kürze sie auf genau einen Satz.")
        print(f"\n--- Summarizer (neue Session {session_b}) ---\n{reply}")
        assert "Aare" in reply or "Bern" in reply, reply
    finally:
        chat.close()
