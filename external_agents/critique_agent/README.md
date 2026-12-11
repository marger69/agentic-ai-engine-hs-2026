---
title: Critique Agent
emoji: 🧐
colorFrom: indigo
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
license: apache-2.0
short_description: A2A agent that evaluates summaries (LLM-as-a-Judge)
---

# Critique Agent (A2A)

Independent A2A agent that evaluates a summary against its original text
(faithfulness, coverage, conciseness, clarity) and returns a JSON verdict.
Built with Google ADK 2.14.1 (`to_a2a`) and a2a-sdk 0.3.26; runs on its own
(own dependencies, own Gemini API key) and is called by the main project over A2A.

The YAML block above is the Hugging Face Space configuration (`sdk: docker`, `app_port: 7860`).

## Files

| File | Role |
|---|---|
| `schema.py` | Output contract (`SummaryEvaluation`) and the verdict rule in code |
| `prompt.py` | LLM-as-a-Judge instruction (input in tags, treated as data only) |
| `agent.py` | ADK `LlmAgent` (`output_schema`, `temperature=0`) with two callbacks – agent logic only |
| `auth.py` | `X-API-Key` middleware and the security scheme of the Agent Card – server code |
| `server.py` | Agent Card + `to_a2a(...)` → ASGI app; `python server.py` starts uvicorn |
| `test_client.py` | Manual A2A client (one real evaluation = one LLM call) |
| `tests/` | Offline tests with a fake model (no key, no costs) |

## Contract

Request: one text message `<ORIGINAL>…</ORIGINAL><SUMMARY>…</SUMMARY>`.
Answer: a completed A2A task whose artifact is a text part with this JSON:

```json
{"overall_score": 1-10,
 "criteria": {"faithfulness": 1-10, "coverage": 1-10, "conciseness": 1-10, "clarity": 1-10},
 "issues": ["..."], "suggestions": ["..."], "verdict": "accept" | "revise"}
```

`verdict` is set by code, not by the model: `accept` only if `overall_score >= 7` and
`faithfulness >= 8` (`after_model_callback`). A request without both tags is answered in code
with `verdict: revise` and no LLM call (`before_model_callback`).

## Endpoints

| Path | Method | Auth |
|---|---|---|
| `/.well-known/agent-card.json` | GET | public |
| `/` (JSON-RPC 2.0, `message/send`) | POST | header `X-API-Key` |

## Configuration

| Name | Kind on Hugging Face | Purpose |
|---|---|---|
| `GOOGLE_API_KEY` | **Secret** | Gemini API key of the critique agent |
| `CRITIQUE_API_KEY` | **Secret** | Shared key clients send in `X-API-Key` |
| `GOOGLE_GENAI_USE_VERTEXAI` | Variable | `FALSE` (Gemini API, not Vertex AI) |
| `PUBLIC_URL` | Variable | Public base URL, used as RPC url in the Agent Card |
| `CRITIQUE_MODEL` | Variable (optional) | Default `gemini-3.5-flash` |
| `HOST`, `PORT` | (image defaults) | `0.0.0.0`, `7860` |

Locally the same names go into `.env` (see `.env.example`); `.env` is git-ignored and
excluded from the Docker build context. No key is ever part of the repository or the image.
Without `CRITIQUE_API_KEY` the server refuses every call except the Agent Card (503).

## Run locally

```powershell
uv venv .venv --python 3.15
uv pip install --python .venv\Scripts\python.exe -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest                 # offline, no LLM call

copy .env.example .env      # fill in GOOGLE_API_KEY and CRITIQUE_API_KEY
docker build -t critique-agent:local .
docker run --rm -p 7860:7860 --env-file .env critique-agent:local
curl http://localhost:7860/.well-known/agent-card.json
$env:CRITIQUE_API_KEY = "<same key>"; .venv\Scripts\python.exe test_client.py   # 1 LLM call
```

## Hosting on Hugging Face

The critique agent runs as the public Docker Space
[`markusgerber/critique-agent`](https://huggingface.co/spaces/markusgerber/critique-agent)
on the free `cpu-basic` hardware:

- Base URL: `https://markusgerber-critique-agent.hf.space`
  (Agent Card: `/.well-known/agent-card.json`, RPC url in the card = this base URL)
- Secrets `GOOGLE_API_KEY`, `CRITIQUE_API_KEY`; variables `GOOGLE_GENAI_USE_VERTEXAI=FALSE`,
  `PUBLIC_URL=https://markusgerber-critique-agent.hf.space`
- Calls without or with a wrong `X-API-Key` get `401`.
- Verified on 2026-12-11: both end-to-end tests passed against the Space (see Open point 2).

Check and wake it:

```powershell
hf spaces info markusgerber/critique-agent      # runtime.stage should be RUNNING
hf spaces restart markusgerber/critique-agent   # if it is PAUSED or SLEEPING
hf spaces logs markusgerber/critique-agent
```

**Quota:** from 2026-12-05 the restart failed for a while with
`Quota exceeded for flavor cpu-basic (requested=1): current=0, limit=0`, and the Space stayed
`PAUSED`. On 2026-12-11 the same restart went through. If the error comes back, either
choose paid hardware for the Space (`cpu-upgrade`, $0.03/h; set a short sleep time so idle
time is not billed) or run the agent locally in Docker (see [Run locally](#run-locally)):
same image, same A2A contract, same `X-API-Key` protection.

## Deploy to a Hugging Face Docker Space

The Space must be **public**: a private Space is only reachable with a Hugging Face token,
which an A2A client would have to send in addition. The agent itself stays protected by `X-API-Key`.

Upload only the files the image needs (no `.env`, no `.venv`, no tests):
`README.md`, `Dockerfile`, `.dockerignore`, `requirements.txt`, `schema.py`, `prompt.py`,
`agent.py`, `auth.py`, `server.py` – with `hf upload … --include …`, a `git push` to the Space
repository (password = access token with write permission) or *Add file → Upload files* in the browser.

```powershell
hf auth login
$space = "<hf-user>/critique-agent"
hf repos create $space --type space --space-sdk docker --public
hf upload $space . . --repo-type space `
  --include README.md --include Dockerfile --include .dockerignore --include requirements.txt `
  --include schema.py --include prompt.py --include agent.py --include auth.py --include server.py

$env:GOOGLE_API_KEY = "<gemini key>"           # secrets are read from the environment, not the command line
$env:CRITIQUE_API_KEY = (python -c "import secrets; print(secrets.token_urlsafe(32))")
hf spaces secrets add $space -s GOOGLE_API_KEY -s CRITIQUE_API_KEY
hf spaces variables add $space -e GOOGLE_GENAI_USE_VERTEXAI=FALSE -e PUBLIC_URL=https://<hf-user>-critique-agent.hf.space
hf spaces wait $space
```

Alternatively set secrets and variables in the Space under *Settings → Variables and secrets*.
If the Space was created with another SDK (e.g. *Static*), `sdk: docker` in this README switches it.

## Use from the main project

The chat agent **Summarizer + Critique (A2A)** (`app/agent_repo/summary_review_agent/`) calls this
agent with ADK's `RemoteA2aAgent` inside an ADK `Workflow`:

```
START → prepare → review_summarizer → record → critique_agent (RemoteA2aAgent) → judge
judge ── Event(route="revise") → review_summarizer   (at most 2 revisions)
      └─ Event(route="done")   → finalize            (best version + compact evaluation)
```

Main project `.env`: `CRITIQUE_AGENT_URL` (Docker `http://localhost:7860`, Hugging Face
`https://<hf-user>-critique-agent.hf.space`), `CRITIQUE_API_KEY` (same value as here),
optional `CRITIQUE_TIMEOUT_SECONDS` (default 60). If the agent cannot be reached, the chat shows
the summary as "nicht evaluiert" and the error is logged (without user content).

End-to-end test (real LLM calls, opt-in):
`$env:RUN_CRITIQUE_E2E="1"; .venv\Scripts\python.exe -m pytest tests/test_summary_review_e2e.py -v --no-cov`

## Open points and workarounds

| # | Point | Status / workaround |
|---|---|---|
| 1 | Hugging Face Space did not start from 2026-12-05: `cpu-basic` quota of the account was 0. Code pushed (commit `63bf482`), Space `PAUSED`. | DONE – restart succeeded on 2026-12-11; secrets and variables set; Space `RUNNING` on `cpu-basic` (see [Hosting on Hugging Face](#hosting-on-hugging-face)). |
| 2 | End-to-end tests (text + file upload, `tests/test_summary_review_e2e.py`, opt-in with `RUN_CRITIQUE_E2E=1`). | DONE against Docker (2026-12-05) and against Hugging Face (2026-12-11, both passed; Space log shows the two `POST /` with Gemini calls). |
| 3 | `temperature=0` with `gemini-3.5-flash` (Gemini API). | DONE – accepted by the API in the end-to-end run (HTTP 200, no warning). |
| 4 | `to_a2a` ignores its `security_schemes` argument when an own `AgentCard` is passed. | WORKAROUND – scheme set directly in the `AgentCard`; enforced by the middleware only. |
| 5 | `to_a2a` has no parameter for card `version` or skill `examples`. | WORKAROUND – own `AgentCard`. |
| 6 | ADK's A2A parts (`RemoteA2aAgent`, `to_a2a`) are experimental. | Accepted – pinned versions (ADK 2.14.1, a2a-sdk 0.3.26). |
| 7 | `RemoteA2aAgent` would send the whole session history. | WORKAROUND – `context_builder` sends one message built from the session state. |
| 8 | `RemoteA2aAgent(httpx_client=…)` is deprecated. | `a2a_client_factory=ClientFactory(ClientConfig(httpx_client=…))` with the `X-API-Key` header. |
| 9 | ADK accepts an Agent Card URL only with `https` or `http` on a loopback host. | Docker via `http://localhost:7860`, Hugging Face via `https`. |
| 10 | Free Spaces sleep when idle; the first call can take longer than the 60 s timeout. | Shown as "nicht evaluiert"; retry, or raise `CRITIQUE_TIMEOUT_SECONDS`. |
| 11 | Task store is in memory (`InMemoryTaskStore`); tasks are lost on restart. | Accepted – every evaluation is a single, independent request. |
| 12 | Main project lock pins ADK 2.15.0, course material is 2.14.1. | Tests pass on both; the critique agent pins 2.14.1. |
