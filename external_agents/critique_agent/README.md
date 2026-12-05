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
Built with Google ADK 2.14.1 (`to_a2a`) and a2a-sdk 0.3.26.

The YAML block above is the Hugging Face Space configuration (`sdk: docker`, `app_port: 7860`).

## Endpoints

| Path | Method | Auth |
|---|---|---|
| `/.well-known/agent-card.json` | GET | public |
| `/` (JSON-RPC 2.0, `message/send`) | POST | header `X-API-Key` |

Request text: `<ORIGINAL>...</ORIGINAL><SUMMARY>...</SUMMARY>`.

## Configuration

| Name | Kind on Hugging Face | Purpose |
|---|---|---|
| `GOOGLE_API_KEY` | **Secret** | Gemini API key of the critique agent |
| `CRITIQUE_API_KEY` | **Secret** | Shared key clients send in `X-API-Key` |
| `GOOGLE_GENAI_USE_VERTEXAI` | Variable | `FALSE` (Gemini API, not Vertex AI) |
| `PUBLIC_URL` | Variable | Public base URL, used as RPC url in the Agent Card |
| `CRITIQUE_MODEL` | Variable (optional) | Default `gemini-3.5-flash` |

Locally the same names go into `.env` (see `.env.example`); `.env` is git-ignored and
excluded from the Docker build context. No key is ever part of the repository or the image.
Without `CRITIQUE_API_KEY` the server refuses every call except the Agent Card (503).

## Run locally

```powershell
copy .env.example .env      # fill in GOOGLE_API_KEY and CRITIQUE_API_KEY
docker build -t critique-agent:local .
docker run --rm -p 7860:7860 --env-file .env critique-agent:local
.venv\Scripts\python.exe test_client.py     # reads CRITIQUE_API_KEY from the environment
```

## Deploy to a Hugging Face Docker Space

The Space must be **public**: a private Space is only reachable with a Hugging Face token,
which an A2A client would have to send in addition. The agent itself stays protected by `X-API-Key`.

```powershell
hf auth login
$space = "<hf-user>/critique-agent"
hf repos create $space --type space --space-sdk docker --public

# Only the files the image needs (no .env, no .venv, no tests)
hf upload $space . . --repo-type space `
  --include README.md --include Dockerfile --include .dockerignore --include requirements.txt `
  --include schema.py --include prompt.py --include agent.py --include auth.py --include server.py

# Secrets: values are read from environment variables of this shell, not from the command line
$env:GOOGLE_API_KEY = "<gemini key>"           # or enter it in the Space settings UI
$env:CRITIQUE_API_KEY = (python -c "import secrets; print(secrets.token_urlsafe(32))")
hf spaces secrets add $space -s GOOGLE_API_KEY -s CRITIQUE_API_KEY

# Variables (not secret). Space URL: https://<hf-user>-critique-agent.hf.space
hf spaces variables add $space -e GOOGLE_GENAI_USE_VERTEXAI=FALSE -e PUBLIC_URL=https://<hf-user>-critique-agent.hf.space
hf spaces wait $space
```

Alternatively set secrets and variables in the Space under *Settings → Variables and secrets*.
Keep `CRITIQUE_API_KEY` for the client side (local `.env` of the main project, step 5).

Check:

```powershell
curl https://<hf-user>-critique-agent.hf.space/.well-known/agent-card.json    # public, no LLM call
.venv\Scripts\python.exe test_client.py --url https://<hf-user>-critique-agent.hf.space   # 1 LLM call
```
