"""Critique agent over real A2A JSON-RPC, with a fake model: no LLM calls, no API key."""

from __future__ import annotations

import json
import uuid
from typing import AsyncGenerator

import pytest
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from starlette.testclient import TestClient

from agent import build_agent, split_input
from schema import SummaryEvaluation, expected_verdict
from server import build_agent_card, create_app

PUBLIC_URL = "https://example-critique.hf.space"
API_KEY = "test-key-not-a-secret"
VALID_TEXT = "<ORIGINAL>Bern had 40 mm of rain.</ORIGINAL><SUMMARY>Bern had rain.</SUMMARY>"


def evaluation(overall: int, faithfulness: int, verdict: str) -> dict:
    return {
        "overall_score": overall,
        "criteria": {"faithfulness": faithfulness, "coverage": 7, "conciseness": 8, "clarity": 8},
        "issues": ["x"],
        "suggestions": ["y"],
        "verdict": verdict,
    }


class FakeLlm(BaseLlm):
    """Returns a fixed answer and counts the calls."""

    model: str = "fake"
    answer: str = ""
    calls: int = 0
    last_request: LlmRequest | None = None

    async def generate_content_async(self, llm_request: LlmRequest, stream: bool = False) -> AsyncGenerator[LlmResponse, None]:
        self.calls += 1
        self.last_request = llm_request
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=self.answer)]))


def rpc_body(text: str) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": "1",
        "method": "message/send",
        "params": {"message": {"role": "user", "parts": [{"kind": "text", "text": text}], "messageId": uuid.uuid4().hex}},
    }


def send(client: TestClient, text: str) -> dict:
    response = client.post("/", json=rpc_body(text), headers={"X-API-Key": API_KEY})
    assert response.status_code == 200
    return response.json()["result"]


def artifact_json(task: dict) -> dict:
    assert task["status"]["state"] == "completed", task["status"]
    texts = [part["text"] for artifact in task["artifacts"] for part in artifact["parts"] if part.get("kind") == "text"]
    return json.loads("".join(texts))


@pytest.fixture
def fake() -> FakeLlm:
    return FakeLlm(answer=json.dumps(evaluation(8, 9, "accept")))


@pytest.fixture
def client(fake: FakeLlm):
    with TestClient(create_app(build_agent(fake), public_url=PUBLIC_URL, api_key=API_KEY)) as test_client:
        yield test_client


def test_agent_card_is_public_and_complete(client: TestClient):
    card = client.get("/.well-known/agent-card.json").json()
    assert card["name"] == "critique_agent"
    assert card["version"] == "1.1.0"
    assert card["url"] == PUBLIC_URL + "/"
    skill = card["skills"][0]
    assert skill["id"] == "evaluate_summary"
    assert skill["examples"] and all("<ORIGINAL>" in e and "<SUMMARY>" in e for e in skill["examples"])


def test_card_url_from_env(monkeypatch):
    monkeypatch.setenv("PUBLIC_URL", "http://localhost:9999/")
    assert build_agent_card().url == "http://localhost:9999/"


def test_valid_request_returns_schema_json(client: TestClient, fake: FakeLlm):
    result = artifact_json(send(client, VALID_TEXT))
    assert SummaryEvaluation.model_validate(result).verdict == "accept"
    assert fake.calls == 1


def test_model_settings(fake: FakeLlm, client: TestClient):
    send(client, VALID_TEXT)
    config = fake.last_request.config
    assert config.temperature == 0
    assert "LLM-as-a-Judge" in config.system_instruction


def test_verdict_rule_overrides_the_model(fake: FakeLlm, client: TestClient):
    fake.answer = json.dumps(evaluation(9, 6, "accept"))  # faithfulness too low for accept
    assert artifact_json(send(client, VALID_TEXT))["verdict"] == "revise"


def test_verdict_rule_upgrades_to_accept(fake: FakeLlm, client: TestClient):
    fake.answer = json.dumps(evaluation(7, 8, "revise"))
    assert artifact_json(send(client, VALID_TEXT))["verdict"] == "accept"


@pytest.mark.parametrize("text", ["only a summary", "<ORIGINAL>text</ORIGINAL>", "<ORIGINAL> </ORIGINAL><SUMMARY>s</SUMMARY>"])
def test_incomplete_input_needs_no_llm_call(fake: FakeLlm, client: TestClient, text: str):
    result = artifact_json(send(client, text))
    assert result["verdict"] == "revise" and "Input incomplete" in result["issues"][0]
    assert fake.calls == 0


@pytest.mark.parametrize(
    ("overall", "faithfulness", "verdict"),
    [(7, 8, "accept"), (10, 10, "accept"), (6, 10, "revise"), (10, 7, "revise")],
)
def test_expected_verdict(overall: int, faithfulness: int, verdict: str):
    assert expected_verdict(overall, faithfulness) == verdict


def test_split_input():
    assert split_input("<original> a </original>\n<SUMMARY>b</SUMMARY>") == {"ORIGINAL": "a", "SUMMARY": "b"}


def test_card_declares_api_key_scheme(client: TestClient):
    card = client.get("/.well-known/agent-card.json").json()  # no key needed: the card is public
    assert card["securitySchemes"]["apiKey"] == {
        "type": "apiKey",
        "in": "header",
        "name": "X-API-Key",
        "description": card["securitySchemes"]["apiKey"]["description"],
    }
    assert card["security"] == [{"apiKey": []}]


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}, {"X-API-Key": ""}])
def test_rpc_without_valid_key_is_rejected(client: TestClient, fake: FakeLlm, headers: dict):
    response = client.post("/", json=rpc_body(VALID_TEXT), headers=headers)
    assert response.status_code == 401
    assert API_KEY not in response.text
    assert fake.calls == 0


def test_only_get_on_the_card_is_public(client: TestClient):
    assert client.post("/.well-known/agent-card.json").status_code == 401
    assert client.get("/").status_code == 401


def test_server_without_configured_key_fails_closed(fake: FakeLlm, monkeypatch):
    monkeypatch.delenv("CRITIQUE_API_KEY", raising=False)
    with TestClient(create_app(build_agent(fake), public_url=PUBLIC_URL)) as unconfigured:
        assert unconfigured.get("/.well-known/agent-card.json").status_code == 200
        response = unconfigured.post("/", json=rpc_body(VALID_TEXT), headers={"X-API-Key": ""})
        assert response.status_code == 503
    assert fake.calls == 0
