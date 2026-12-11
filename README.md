# Agentic AI Engineering

This guide walks you through setting up a GCP account, the Google Cloud CLI, and the agentic AI application that we will extend throughout the lecture. Follow all steps in order. By the end you will have the application running locally — a greeting agent will be ready to answer your questions and help you prepare for the upcoming sessions.

**Live on Cloud Run:** https://agentic-ai-engineering-kmziposh7a-ey.a.run.app (public; deployment details in [deploy/README.md](deploy/README.md#17-verify-the-deployment-and-open-the-ui)).

## 1. Prerequisites

Install
- [Python 3.15.2](https://www.python.org/downloads/release/python-3152/)
  - **Windows:** check "Add Python to PATH" during installation, or set manually:
    - `PATH` — add `C:\Users\<YOU>\AppData\Local\Programs\Python\Python315\` and `...\Scripts\`
    - `PYTHONPATH` — (optional) path to your project root so imports resolve correctly
  - **macOS / Linux:** Python is typically available on `PATH` automatically after install
- Create a [Google Cloud Platform](https://console.cloud.google.com) account if you don't already have one
- Install [Google Cloud CLI](https://docs.cloud.google.com/sdk/docs/install-sdk) following the instructions in the link.

## 2. Google Cloud Setup

### 2.1 Create a GCP project

1. Go to [Google Cloud Console — New Project](https://console.cloud.google.com/projectcreate)
2. Enter a **Project name** (e.g. `agentic-ai-engineering`)
3. Select a **Billing account** (required for Gemini Enterprise Agent Platform and Cloud Run)
4. Click **Create** and wait for the project to be provisioned
5. Note your **Project ID** (shown below the project name) — you will need it in later steps

> **Tip:** The project ID is immutable and globally unique. It may differ from the project name.

### 2.2 Set a GCP billing limit

1. Open the [Google Cloud Console - Billing](https://console.cloud.google.com/billing)
2. Select the **billing account** linked to your project
3. In the left menu, click **Budgets & Alerts**
4. Click **Create Budget**
5. Choose:
   - **Scope:** Billing account or project
   - **Budget amount:** e.g. $50/month
6. Set **alert thresholds:** 50%, 90%, 100%

This will notify you by email when spending reaches each threshold.


### 2.3 Google Login & Authentication

Initialize gcloud and log in:

```bash
gcloud init
```

List authenticated accounts:

```bash
gcloud auth list
```

If necessary, switch to the correct account:

```bash
gcloud config set account <YOUR_ACCOUNT_EMAIL>
```

Verify the active project:

```bash
gcloud config get-value project
```

Set the active project, if necessary:

```bash
gcloud config set project <PROJECT_ID>
```

Log in and create Application Default Credentials (ADC):

```bash
gcloud auth application-default login
```

Set the ADC quota project, if a corresponding error message appears:

```bash
gcloud auth application-default set-quota-project <PROJECT_ID>
```

> **Note:** The ADC credentials file is saved at:
> - **Windows:** `%APPDATA%\gcloud\application_default_credentials.json`
> - **macOS / Linux:** `~/.config/gcloud/application_default_credentials.json`
>
> Add this path to your `.env` as `GOOGLE_APPLICATION_CREDENTIALS`.

More help: [gcloud CLI cheat sheet](https://docs.cloud.google.com/sdk/docs/cheatsheet)

### 2.4 Create a Cloud Storage bucket

Create a bucket to store agent artifacts:

```bash
gcloud storage buckets create gs://<BUCKET_NAME> \
  --project=<PROJECT_ID> \
  --location=europe-west3 \
  --uniform-bucket-level-access
```

Replace `<BUCKET_NAME>` with a globally unique name (e.g. `agentic-ai-eng-<PROJECT_ID>`), then set it in `.env`:

```env
GOOGLE_CLOUD_STORAGE_BUCKET=<BUCKET_NAME>
```

> **Note:** Bucket names are globally unique across all GCP projects. A common convention is to include your project ID in the name to avoid conflicts.

### 2.5 Enable the Gemini Enterprise Agent Platform API

Enable the [Gemini Enterprise Agent Platform API](https://console.cloud.google.com/apis/enableflow?apiid=aiplatform.googleapis.com) (formerly Vertex AI, service ID `aiplatform.googleapis.com`), or run:

```bash
gcloud services enable aiplatform.googleapis.com --project=<PROJECT_ID>
```


## 3. IDE Setup — VS Code (Recommended)

Install [Visual Studio Code](https://code.visualstudio.com/) and open the project folder.

### 3.1 Create the virtual environment and select the interpreter

VS Code can create the `.venv` and register the Python interpreter in one step — no terminal required:

1. Open the Command Palette: `Ctrl+Shift+P`
2. Type **Python: Create Environment** and press Enter
3. Select **Venv**
4. Select **Python 3.15.2** as the base interpreter
5. When asked which dependencies to install, tick **`pyproject.toml`** — VS Code will install all packages automatically

VS Code sets the new environment as the active interpreter immediately. You will see **('.venv': venv)** in the status bar at the bottom-left. New terminals opened inside VS Code will have the environment activated automatically.

> **Tip:** If the `.venv` already exists (e.g. created with `python -m venv .venv` in the terminal), skip the steps above. Use **Python: Select Interpreter** instead and choose the **('.venv': venv)** entry.

Activate the virtual environment:

**Windows (PowerShell):**
```powershell
& .\.venv\Scripts\Activate.ps1
```

**macOS / Linux (bash / zsh):**
```bash
source .venv/bin/activate
```

### 3.2 AI Coding Assistant — Claude Code in VS Code

[Claude Code](https://code.claude.com/docs/en/vs-code) is the agentic coding assistant we use throughout the lecture. It runs inside VS Code, reads the project, explains code, proposes changes as diffs, and runs commands. It is included with a Claude Pro subscription. You don't need an API key.

> **Note:** This guide covers VS Code only. If you use a different IDE, you are responsible for setting up Claude Code there yourself. The [Claude Code documentation](https://code.claude.com/docs) is a good starting point.

#### Subscribe to Claude Pro with monthly billing

1. Go to [claude.ai](https://claude.ai) and sign up or log in
2. Click your initials or name in the lower-left corner, then **Settings → Billing**
3. Click **Upgrade plan**, then **Get Pro plan**
4. Select the **monthly** billing period
5. Enter your payment details and click **Subscribe**

#### Install the VS Code extension

Requires **VS Code 1.94.0 or later** (check under **Help → About**).

1. Open the Extensions view: `Ctrl+Shift+X` (macOS: `Cmd+Shift+X`)
2. Search for **Claude Code** (publisher: Anthropic, ID `anthropic.claude-code`) and click **Install**
3. If the extension doesn't appear afterwards, run **Developer: Reload Window** from the Command Palette

#### Sign in with your Pro account

1. Open Claude Code: click the **Spark icon** in the editor toolbar (top-right, visible when a file is open) or in the Activity Bar (left). You can also click **✻ Claude Code** in the status bar (bottom-right).
2. Click **Sign in** and complete authorization in the browser using your Claude Pro account
3. Return to VS Code. The **Learn Claude Code** walkthrough appears, and you can reopen it later via **Claude Code: Open Walkthrough**.

See [section 7](#7-working-with-claude-code) for how to use Claude Code.

## 4. Project Setup

With the `.venv` activated (section 3.1), install [uv](https://docs.astral.sh/uv/) into it. You don't need a global uv installation:

```bash
pip install uv
```

Install dependencies and set up the project:

```bash
uv lock
uv sync
uv pip install -e .
```

`uv sync` also installs the `dev` dependency group: pytest and the ADK evaluation tools (see [Agent evaluation (ADK)](#agent-evaluation-adk--implemented)). The Cloud Run image doesn't include them.

## 5. Configure `.env`

Copy the example and fill in your values:

```bash
cp .env.example .env
```

Required variables:

- `GOOGLE_APPLICATION_CREDENTIALS` — path to your ADC credentials file
- `GOOGLE_CLOUD_PROJECT` — your GCP project ID
- `GOOGLE_CLOUD_STORAGE_BUCKET` — your Cloud Storage bucket name

## 6. Run the Application locally

On Windows (PowerShell), use the project's interpreter directly. This also works
when PowerShell's execution policy prevents activating the virtual environment:

```powershell
& .\.venv\Scripts\python.exe -m uvicorn agentic_ai_main:app --reload --port 8000
```

On macOS / Linux, with the virtual environment activated:

```bash
uvicorn agentic_ai_main:app --reload --port 8000
```

The application will be available at **http://localhost:8000**. The chat interface is served at the root path `/`.

When you open the chat, the **greeting agent** welcomes you. It is the default agent: a teaching assistant for this lecture. Ask it for help with setting up and running the project, or for resources to prepare for the upcoming sessions.

The agent **Summarizer + Critique (A2A)** also needs the critique agent. It runs as a
**Hugging Face Docker Space** (`CRITIQUE_AGENT_URL=https://markusgerber-critique-agent.hf.space`,
`CRITIQUE_API_KEY` = the Space's secret); see
[external_agents/critique_agent/README.md](external_agents/critique_agent/README.md#hosting-on-hugging-face).

To run it **locally in Docker** instead (port 7860, `CRITIQUE_AGENT_URL=http://localhost:7860`),
start Docker Desktop, then:

```powershell
cd external_agents\critique_agent
docker build -t critique-agent:local .
docker run -d --name critique-agent -p 7860:7860 --env-file .env critique-agent:local
```

If the critique agent cannot be reached, that agent shows its summaries as "nicht evaluiert".

### System architecture — IMPLEMENTED

One FastAPI app serves the chat UI and runs every agent with its own ADK `Runner`. External
pieces are the weather MCP server, the critique agent (A2A) and the Google Cloud services.

```mermaid
flowchart LR
  UI["Browser chat UI<br/>chat.html, WebSocket /api/v1/ws/chat"] --> API["FastAPI<br/>agentic_ai_main.py"]
  API --> H["AgentTeamHandler<br/>one ADK Runner per agent"]
  H --> REG{{"Agent registry<br/>agent_registry.py"}}
  REG --> G["greeting_agent"]
  REG --> S["summaryzer_agent<br/>LlmAgent"]
  REG --> R["summary_review_agent<br/>Workflow"]
  REG --> W["weather_risk_agent<br/>Workflow + human approval"]

  S --> WEB["google_search_agent, url_context_agent<br/>(AgentTool) + load_web_page"]
  S --> WA["swiss_weather_agent<br/>McpToolset"]
  S --> DOC["save / list / load_document"]
  S --> OKF["OkfToolset<br/>okf_search, okf_read, ..."]
  S --> MEM["preload_memory, load_memory<br/>memorize_session, remember_fact"]

  R --> RS["review_summarizer<br/>okf_search, okf_read"]
  R --> CA["critique_agent<br/>RemoteA2aAgent"]
  R --> DOC

  WA --> MCP["Weather MCP server<br/>STDIO or Streamable HTTP"]
  W --> MCP
  MCP --> OM[("Open-Meteo API")]
  CA -- "A2A JSON-RPC, X-API-Key" --> EXT["Critique agent<br/>external A2A server, Docker"]
  OKF --> KB[("knowledge/<br/>OKF bundle")]
  RS --> KB
  DOC --> ART[("Artifact service<br/>GCS bucket or memory")]
  MEM --> MB[("Vertex AI Memory Bank<br/>Agent Runtime")]
  H --> SES[("Session service<br/>Vertex or in-memory")]
```

Where data lives and how long it survives:

| Store | Scope | Survives | Holds |
|---|---|---|---|
| Session state, no prefix | one session | until "New Session" | `last_summary`, `summary_count`, `review_*` |
| Session state, `user:` | all sessions of a user in one app | see [State and session](#state-and-session--implemented) | `user:summary_length` |
| Memory Bank | `app_name` + `user_id` | restarts and new sessions | facts about the user |
| Artifacts | session, or user (`user:` file names) | restarts (GCS; bucket deletes objects after 30 days) | uploads, saved summaries |
| `knowledge/` | everyone, read-only | it is part of the repository | team rules for summaries |
| Weather risk store | one analysis | restarts (SQLite or Cloud Storage) | workflow state and audit trail |

**Regions.** Gemini, Agent Runtime, Cloud Run, the build, the buckets and the logs are in
`europe-west3` (Frankfurt), container images in the EU multi-region. Exceptions: the optional
RAG Engine is in `us-central1`, because its Serverless mode exists only there (see
[Vertex AI RAG Engine](#vertex-ai-rag-engine--implemented)); the Google-managed audit logs are
`global`; the trace storage is in `us` until it is reprovisioned. Full table:
[deploy/README.md](deploy/README.md#11-architecture). Logging, metrics, tracing and audit logs
of the Cloud Run deployment, investigated with real data: [docs/observability.md](docs/observability.md).

Details: [State and session](#state-and-session--implemented),
[Memory Bank](#memory-bank-long-term-memory--implemented),
[docs/backend_architecture.md](docs/backend_architecture.md) (FastAPI, WebSocket protocol),
[docs/artifact_service.md](docs/artifact_service.md),
[docs/a2a_overview.md](docs/a2a_overview.md),
[Wissensbasis](#wissensbasis-warum-okf-statt-vertex-ai-rag-engine--implemented),
[Weather Risk Intelligence Team](#weather-risk-intelligence-team-demonstrator).

### Summarize text and documents

Select **Summarizer Agent** in the sidebar. Paste text into the chat or attach
one document using the paperclip button, optionally adding instructions. Send
with Enter; use Shift+Enter for a new line. Supported uploads are UTF-8 `.txt`
and `.md` files and text-based `.pdf` files, up to 2 MiB and 200,000 extracted
characters; PDFs are limited to 50 pages. Scanned PDFs requiring OCR and
password-protected PDFs are not supported.

The document text is sent to the configured model for summarization. The
uploaded file is stored as a session artifact (`ARTIFACT_SERVICE=memory` or
`gcs`, see [docs/artifact_service.md](docs/artifact_service.md)) and listed in
the **Artifacts** tab. The Summarizer saves a summary as Markdown or PDF only
when you ask for it ("Speichere das als PDF für später") and can load saved
documents in later sessions. This agent's conversation is kept only in the
server's memory for the lifetime of the WebSocket connection, including on
Cloud Run. Disconnecting or starting a new session discards the conversation,
not the artifacts.

### State and session — IMPLEMENTED

**Scopes used.** State is a dictionary per session; the key prefix decides how far a value
reaches (ADK merges `user:` and `app:` values into every session of the same user or app).

| Prefix | Lifetime | Example in this project | Where |
|---|---|---|---|
| none | this session | `summary_count` (summaries in this session), `last_summary` (via `output_key`), `review_*` (data passed between workflow nodes) | [tools.py:46](app/agent_repo/summaryzer_agent/tools.py#L46), [agent.py](app/agent_repo/summaryzer_agent/agent.py) `output_key`, [workflow.py](app/agent_repo/summary_review_agent/workflow.py) |
| `user:` | every session of the same user in this app | `user:summary_length`, set by `save_summary_preference`, read in the instruction as `{user:summary_length?}` | [tools.py:31](app/agent_repo/summaryzer_agent/tools.py#L31), [prompt.py](app/agent_repo/summaryzer_agent/prompt.py) |
| `temp:` | this invocation only, never stored | `temp:summary_counted` | [tools.py:47](app/agent_repo/summaryzer_agent/tools.py#L47) |
| `app:` | every user of the app | not used: no value should be shared by all users | – |

**How a value gets into the state.** A tool writes `tool_context.state[...]`; ADK puts the
change into the `state_delta` of the tool-response event. `output_key` does the same with the
agent's final answer. The session service applies the delta when it appends the event, and
sets `last_update_time` to that moment. Without an event there is no state change.

**Session lifecycle.**
- Selecting an agent creates a session or reuses the open one; **New Session** creates a new
  one: unprefixed state starts empty, `user:` state is kept.
- The two document agents (Summarizer, Summarizer + Critique) use a private
  `InMemorySessionService` per WebSocket connection, so uploaded documents never leave the
  server process. Their sessions and `user:` state end when the browser tab reloads or
  disconnects; long-term facts belong in the [Memory Bank](#memory-bank-long-term-memory--implemented).
- All other agents use `SESSION_BACKEND`: `IN_MEMORY` locally, `VERTEX`
  (`VertexAiSessionService`) on Cloud Run.

**Session log.** After every turn [agent_team_handler.py](app/handlers/agent_team_handler.py)
(`_log_session`) logs the session: real example from 2026-12-06, Summarizer, paper upload:

```
Session state after turn  app_name=summaryzer_agent_app event_count=16
  last_update_time=1796571543.560833 state_keys=['last_summary', 'summary_count']
  tool_calls=['okf_search', 'okf_read', 'okf_read', 'count_summary'] user_id=user-12345
```

What the log shows:
- `event_count` grew from 6 to 16 in this turn: the user message, four tool calls with one
  response each, and the answer. A turn without tools adds exactly two events.
- `temp:summary_counted` never appears in `state_keys`: `temp:` values are not stored.
- `preload_memory` never appears in `tool_calls`: it is no function call but adds the memories
  to the request before the model sees it.
- For document agents the state values are logged as `<omitted>`, only the keys: `review_original`
  holds the user's document.

**Recorded evidence.** [docs/evidence/session-dump-2026-12-06.md](docs/evidence/session-dump-2026-12-06.md)
lists every event of two real Summarizer sessions with its `state_delta`
(`scripts/dump_session.py`): `user:summary_length` crosses into session 2, `summary_count` does not.

**Limitation.** The user ID is fixed: `USER_ID = "user-12345"` in [config.py:24](app/config.py#L24),
because the app has no login. All browser users therefore share `user:` state and the Memory
Bank. Per-user scoping is wired through (`user_id` goes to every session and memory call) but
needs an authenticated user ID to mean anything.

### Memory Bank (long-term memory) — IMPLEMENTED

**Setup.** [memory_bank_handler.py](app/context/memory/memory_bank_handler.py) creates a
`VertexAiMemoryBankService` for the Agent Runtime that
[agent_engine.py](app/context/agent_engine.py) finds or creates (display name
`agentic-ai-engineering-memory`, or `AGENT_ENGINE_ID`). The generation model and the
embedding model (`EMBEDDING_MODEL`, EU endpoint) are pinned so that Memory Bank stays in
`MEMORY_BANK_LOCATION`. If the runtime cannot be reached, the app runs without memory and
logs a warning. Of the document agents only the Summarizer gets the service (`has_memory` in
the agent registry); its memory tools exist only there.

**Saving: three ways, all deliberate.**

| Way | Trigger | What is stored |
|---|---|---|
| `memorize_session` | the user asks ("Merk dir das") | Memory Bank extracts facts about the user from the session's events (LLM, asynchronous, merged with existing memories) |
| `remember_fact` | the user asks to remember one fact | exactly that sentence, no extraction (`add_memory`) |
| `autosave_session_to_memory` | after every turn, only with `SUMMARIZER_MEMORY_AUTOSAVE=TRUE` | like `memorize_session` |

Saving is off by default because a Summarizer session contains whole documents; the
instruction also forbids storing document content, only facts about the user.

**Loading: Preload and Load together.**
- `preload_memory` runs in code before **every** model request: it searches the memories with
  the text of the current user message and adds the hits to the request as a
  `<PAST_CONVERSATIONS>` block (transient user content: sent to the model, not stored in the
  session; `google/adk/tools/preload_memory_tool.py` in ADK 2.15.0).
  Preferences such as "always three bullet points" apply without the model having to think of
  it. Cost: one memory search per request.
- `load_memory` is a tool the model calls when it decides to: for "Was weisst du über mich?",
  or when the similarity search with the current message found nothing useful.

**Scope.** ADK stores and searches memories under `app_name` + `user_id`
(`summaryzer_agent_app` + `USER_ID`); see the limitation above: without login all users share
one memory.

**Checking that memory crosses sessions.**
1. Summarizer: "Ich möchte Zusammenfassungen immer als drei Bullet Points. Merk dir das."
   The log shows `Fact stored in memory bank` or `Session sent to memory bank`.
2. Reload the page (new connection, new session), wait about a minute for the extraction.
3. "Was weisst du über mich?" → `load_memory` finds the preference. Or paste a text: the
   summary comes as three bullet points without being asked (`preload_memory`).

A recorded run of these steps against the running app, with the Memory Bank empty before it:
[docs/evidence/run-2026-12-06.md](docs/evidence/run-2026-12-06.md), section 3
(`scripts/collect_evidence.py`; overview of all evidence in [docs/evidence/](docs/evidence/README.md)).

Memory Bank generation, embeddings and the preload search per request are billed by Google
Cloud (see the [Agent Platform pricing page](https://cloud.google.com/gemini-enterprise-agent-platform/generative-ai/pricing)).

### Swiss weather MCP server

The Summarizer can also answer questions about current weather in Swiss places.
The path is: user -> Summarizer -> weather specialist -> MCP tool
`get_current_swiss_weather` -> Open-Meteo geocoding and forecast APIs -> agent.
The tool returns structured JSON with the resolved location, time zone, values,
units, weather description, and source; invalid or ambiguous places and API
failures produce explicit errors. Current conditions are **model estimates**,
not weather-station observations.

[Open-Meteo](https://open-meteo.com/en/docs) was chosen because it includes
Swiss locations and weather models and needs no API key for non-commercial
use, unlike services that require account credentials. Its
[free-use terms](https://open-meteo.com/en/terms) limit usage to 600 calls per
minute, 5,000 per hour, and 10,000 per day and require attribution under
[CC BY 4.0](https://open-meteo.com/en/licence). The server uses the free
non-commercial endpoints; commercial use requires a different arrangement.
The agent/model may have separate charges.

Install the project's dependencies as described in section 4 (`uv sync`).
The MCP SDK and HTTP client are included. No weather API environment variables
or secrets are required. The existing Gemini credentials and network access
are still required for the agent.

By default the agent automatically starts the MCP server as a separate STDIO
process when a weather question needs it. No separate server startup is needed,
either locally or in the existing Cloud Run application image. To use an
already-running HTTP MCP server instead, set `WEATHER_MCP_URL` before starting
the application, for example in PowerShell:

```powershell
$env:WEATHER_MCP_URL = "http://127.0.0.1:8081/mcp"
& .\.venv\Scripts\python.exe -m uvicorn agentic_ai_main:app --reload --port 8000
```

In another PowerShell terminal, start the HTTP MCP server without Docker:

```powershell
$env:PORT = "8081"
& .\.venv\Scripts\python.exe app\weather_mcp\server.py --transport streamable-http
```

Or build and run the standalone MCP container from the repository root:

```powershell
docker build -f app\weather_mcp\Dockerfile -t swiss-weather-mcp .
docker run --rm -p 127.0.0.1:8081:8080 swiss-weather-mcp
```

The HTTP server listens on `PORT` (default `8080`) and exposes the stateless
MCP endpoint `/mcp`; `8081` above is the host port. `MCP_HOST` defaults to
`127.0.0.1` locally and is set to `0.0.0.0` inside the container. Stop the
server with Ctrl+C. The HTTP server has **no authentication**: bind Docker to
loopback as above, and do not
expose it publicly. For remote deployment use a private, authenticated,
TLS-protected gateway and configure an accessible trusted endpoint. The
automatic STDIO mode avoids exposing a separate service on Cloud Run.

Select **Summarizer** in the application and try:

- `Wie ist das aktuelle Wetter in Bern? Fasse die wichtigsten Informationen kurz zusammen.`
- `Wie ist das aktuelle Wetter in Xyzortunbekannt123?` (expected: place not found)
- `Fasse diesen Text zusammen: Heute war es sonnig.` (no weather lookup needed)

Run the automated tests with:

```powershell
& .\.venv\Scripts\python.exe -m pytest tests\test_weather_mcp.py tests\test_summaryzer_agent.py --no-cov
```

These tests mock Open-Meteo responses for success and failures, exercise MCP
tool discovery over STDIO and check agent delegation with a mocked model.
The example queries above additionally test the real model and weather API;
they require working Gemini billing and Internet access.

### Tools in ADK: how they are built and added — IMPLEMENTED

An ADK agent can only act through the **tools** in its `tools=[...]` list. The model
sees each tool's **name, description and parameter schema**, decides whether to call
it and with which arguments; ADK runs the call and sends the result back to the model.
This project uses four kinds of tools:

| Kind | How it is built | Example in this project |
|---|---|---|
| **Function tool** | A plain Python function. ADK wraps it in a `FunctionTool`: the function name becomes the tool name, the **docstring** the description, the **type hints** (and `Args:` section) the parameter schema. Return a `dict` (e.g. `{"status": "error", ...}`) so the model can read errors. | `load_web_page` (from ADK) in the Summarizer: `app/agent_repo/summaryzer_agent/agent.py:78` |
| **Built-in tool** | Provided by the model (Gemini) and run on Google's side; imported, not written. | `google_search` (`agent.py:29`), `url_context` (`agent.py:40`) |
| **Agent as tool** | `AgentTool(agent=...)`: a whole agent becomes one tool of another agent (it gets a request, returns its final answer). | `AgentTool(google_search_agent)`, `AgentTool(url_context_agent)`, `AgentTool(weather_agent)` (`agent.py:75-77`) |
| **MCP tools** | Tools of an MCP server, discovered at runtime by `McpToolset(connection_params=..., tool_filter=[...])`. The server side defines them like function tools (FastMCP: `@mcp.tool()` + docstring + type hints). | Server: `@mcp.tool() get_current_swiss_weather(place, latitude=None, longitude=None)` in `app/weather_mcp/server.py:108`; client: `McpToolset(..., tool_filter=["get_current_swiss_weather"])` in `agent.py:65` |

**Building a function tool** (pattern used by the MCP tool, `app/weather_mcp/server.py:108`):

```python
@mcp.tool()                              # in a plain ADK agent: just pass the function
async def get_current_swiss_weather(
    place: str, latitude: float | None = None, longitude: float | None = None,
) -> dict[str, Any]:
    """Get current modelled weather for a Swiss city, town, or postal code.

    Args:
        place: Swiss place name or postal code, optionally followed by a canton.
        latitude: Optional latitude of the intended place ...
    """
```

The docstring is the **contract for the model**: it decides *when* the tool is used.
Type hints make the arguments checkable; errors are returned as structured data, not
raised as stack traces.

**Adding tools to an agent** (`app/agent_repo/summaryzer_agent/agent.py:68-80`):

```python
summaryzer_agent = LlmAgent(
    name="summaryzer_agent", model=config.DEFAULT_LLM_MODEL, instruction=SUMMARYZER_INSTRUCTION,
    tools=[
        AgentTool(agent=google_search_agent, propagate_grounding_metadata=True),  # built-in, wrapped
        AgentTool(agent=url_context_agent),                                        # built-in, wrapped
        AgentTool(agent=weather_agent),                                            # MCP toolset, wrapped
        load_web_page,                                                             # function tool
    ],
)
```

**Why the `AgentTool` wrappers?** With Gemini, a built-in tool such as `google_search`
or `url_context` cannot be combined with other tools (function tools, MCP tools,
another built-in tool) in **one** agent / model request. ADK's documented
workaround is to give each built-in tool its own small agent and add that agent with
`AgentTool`. `tests/test_summaryzer_agent.py::test_web_tools_use_separate_model_requests`
checks that each built-in tool is sent in its own model request. The weather
specialist is wrapped as well, so its MCP tool and its instruction ("Swiss places only,
say that values are model estimates") stay together.

**Which tool when?** The Summarizer's instruction (`prompt.py`, `WEB_TOOLS_EXTENSION`)
tells the model: `google_search_agent` for a topic without a source, `url_context_agent`
for given URLs, `load_web_page` only as a fallback, the weather specialist for Swiss
weather. The choice is made by the model (not by code) – unlike the Weather Risk Team below.

### Web tools compared: `google_search`, `url_context`, `load_web_page`

All three bring web content into the Summarizer, but they answer different questions:
`google_search` finds sources for a **topic**, `url_context` and `load_web_page` read a
**given URL**.

| | `google_search` (built-in, via `google_search_agent`) | `url_context` (built-in, via `url_context_agent`) | `load_web_page` (function tool) |
|---|---|---|---|
| Input | a question or topic; the model writes its own search queries | URLs in the request | exactly one URL |
| Where the content comes from | Google Search results, chosen by Google and the model | the given page, fetched by Gemini on Google's side | the given page, fetched by **this server** (Python `requests` + BeautifulSoup) |
| What the agent gets back | an **answer of the model**, grounded on search results, with source list | an **answer of the model**, grounded on the page | the **raw extracted text** of the page |
| Sources | several, often third-party sites; links are `vertexaisearch` redirect URLs, the titles name the domains | the given page | the given page |
| Extra model request | yes (own agent, own request) | yes (own agent, own request) | no (text goes into the Summarizer's context) |
| Combinable with other tools in one agent | no → needs `AgentTool` | no → needs `AgentTool` | yes |
| Network from our server | not needed | not needed | needed; ADK blocks private/loopback addresses |
| Errors | no "page missing": it always finds *something*, possibly on a related topic | soft and inconsistent: the model writes a text, sometimes saying the page failed | hard and visible: `Failed to fetch url: …` |
| Cost | model tokens; grounding with Google Search is priced separately ([pricing](https://cloud.google.com/gemini-enterprise-agent-platform/generative-ai/pricing)) | model tokens incl. page content (`tool_use_prompt_token_count`) | page text counts as input tokens of the Summarizer |
| Typical use | topic or claim without a source, current information | summarize / analyse given URLs | fallback, or when the exact text is needed |

**Example results — two runs on 2026-12-06** with
[`scripts/compare_web_tools.py`](scripts/compare_web_tools.py) (model `gemini-3.5-flash`;
numbers vary between runs, both runs are shown as a range).

Question: *"Fasse in 2 Sätzen zusammen, was diese API liefert und ob ein API-Key nötig ist: &lt;target&gt;"*

| Case | `load_web_page` | `url_context_agent` | `google_search_agent` |
|---|---|---|---|
| 1 page exists: `https://open-meteo.com/en/docs/geocoding-api` | 0.2 s, **3,373 characters** of raw text (*"Geocoding API \| Open-Meteo.com Search locations globally …"*), still to be summarized | 6.4–7.4 s, 110 prompt + **2,053 tool tokens**; correct answer (coordinates, elevation, time zone; no key below 10,000 requests/day); source: the page | 9.4–33.5 s, 2–5 search queries; correct answer plus population from other sources; sources: open-meteo.com **and** sandbase.ai, aisa.one, apify.com |
| 2 page missing: `https://open-meteo.com/does-not-exist-xyz` | 0.1 s, `Failed to fetch url: …` | 6.2–6.9 s; run 1 says the URL does not exist, **run 2 does not mention it**; both answer about Open-Meteo in general | 5.0–6.8 s; **run 1 does not mention the missing page**, run 2 does; both answer about the weather API instead of the geocoding API |
| 3 topic, no URL: *"die Open-Meteo Geocoding API"* | not applicable | not applicable | 4.7–5.9 s, correct answer; sources in run 2 only aisa.one, sandbase.ai, github.com, dev.to – **not** open-meteo.com |

**Conclusion.**
- `google_search` is the only tool for a topic without a source, and it gave correct answers
  in all runs. But its sources are whatever ranks: third-party pages next to (or instead of)
  the original. That is why the instruction asks the Summarizer to name the sources it relied
  on, and why it should not be used when the user gave a URL.
- `url_context` gives a ready answer and is the better first choice for "summarize this URL".
- `load_web_page` is cheaper, faster and more transparent (you see exactly what was read), and
  it is the only tool that fails loudly. Case 2 shows why the instruction says *"Never claim to
  have read a page that could not be loaded"* and keeps `load_web_page` as the fallback: both
  built-in tools answered from general knowledge and only sometimes said the page was missing.
- Limits: one API, three cases, two runs – no systematic evaluation. JavaScript-rendered pages
  and pages behind login were not tested (`load_web_page` does not run JavaScript).

### Weather Risk Intelligence Team (demonstrator)

Status legend used in this section and in `EXPLANATION_WEATHER_RISK_SYSTEM.md`:
**IMPLEMENTED** (code and tests exist), **PROTOTYPE / SIMULATED** (works, but
with simulated data or illustrative rules), **PLANNED** (not implemented).

#### Purpose and use case

The team answers a question that is larger than "How is the weather?": *which
potentially insurance-relevant effects could the weather situation have, and
which reactions could make sense?* Example: *"Analyse the current weather
situation with respect to possible insurance-relevant weather risks"* for
Bern. The output contains weather events, hypothetical impacts, data quality,
confidence, unknowns and a workflow/audit record. It never states that a loss
will occur.

This is **not a production decision system**, an official warning, or an
insurance assessment. Real data are modelled (not measured), simulated data
are labelled `SIMULATED DATA`, and generated text is not fact-checked. No
customer communication or any other external action is executed, not even
after an approval. Weather risk and insurance risk are separate concepts: the
insurance risk is always `UNKNOWN` because no exposure, contract or claims data
exist.

The Summarizer, the weather MCP server and the original
`POST /api/v1/weather-risk` demo are unchanged. A didactic explanation for a
class discussion (architecture and workflow diagrams, failure scenarios,
critical reflection) is in [EXPLANATION_WEATHER_RISK_SYSTEM.md](EXPLANATION_WEATHER_RISK_SYSTEM.md).

#### Architecture — IMPLEMENTED

Principle: **code controls the workflow, AI agents perform specialised
reasoning.** Everything about order, routing, parallelism, retries, timeouts,
quality gates, validation and the human gate is ordinary Python.

```
Chat at / : agent "Weather Risk Management KI-Agent" in the sidebar (chat.html, js/chat.js + js/weather_risk_chat.js)
  <- Server-Sent Events: validated step events (app/weather_risk/chat_events.py)
  -> FastAPI router (app/api/v1/weather_risk_router.py): optional token check, persistence
    -> workflow engine (app/weather_risk/team.py): nodes, stages, gates, retry, timeout
         |- agent phase as ADK Workflow graph (adk_team_workflow.py): fan-out, JoinNode, stage nodes
         |- WeatherProvider (provider.py): MCP/Open-Meteo or simulated.py
         |- rule-based events and thresholds (events.py), routing rules (routing.py)
         |- optional ML model (ml.py)
         |- 8 AI agents via ADK (agents.py) with validated outputs (outputs.py, gates.py)
         '- state + audit (state.py) -> SQLite or Cloud Storage (storage.py)
```

| Module (`app/weather_risk/`) | Responsibility |
|---|---|
| `team.py` | The programmatic workflow (`analyze_team`), human decisions |
| `adk_team_workflow.py` | The agent phase as ADK `Workflow` graph (`START`, `FunctionNode`, fan-out, `JoinNode`) |
| `chat_events.py` | Chat view: Pydantic events derived from the workflow state (observer only, no workflow logic) |
| `routing.py` | Central, replaceable routing rules (`DEFAULT_RULES`), topic bundling, approval rule |
| `gates.py` | Quality gates (`PASS/FAIL/RETRY/HUMAN_REVIEW`), data quality, semantic output checks |
| `events.py` | Rule-based event detection and thresholds |
| `outputs.py` | Structured agent outputs with guards |
| `agents.py` | Agent roles/instructions and the minimal input per agent |
| `state.py` | `WeatherRiskWorkflowState`, node records, audit events, error taxonomy |
| `provider.py`, `simulated.py` | `WeatherProvider` interface, MCP provider, simulated provider |
| `ml.py` | Optional `WeatherRiskModel` adapter |
| `settings.py` | Environment-based configuration |
| `storage.py`, `observability.py`, `service.py` | Persistence with optimistic concurrency; structured logging; "run and persist" shared by the API and the chat agent |
| `workflow.py` | Original single-pass demo (kept) and shared weather models |

#### Agents — IMPLEMENTED

| Agent | Output model | Needs AI because |
|---|---|---|
| Weather Data Analyst | `WeatherAnalysisResult` | interprets parameters and data quality in context |
| Severe Weather Risk Agent | `WeatherRiskResult` | explains the rule-based levels; cannot change them |
| Insurance Impact Agent | `InsuranceImpactResult` | translates events into hypothetical, topic-bound impacts |
| Claims Impact Agent | `ClaimsImpactResult` | reasons about claims-handling relevance; volume is always `UNKNOWN` |
| Prevention & Customer Support Agent | `PreventionResult` | proportionate, general proposals for humans |
| Risk & Governance Agent | `GovernanceResult` | independent review of data, privacy, oversight |
| Devil's Advocate | `DevilsAdvocateResult` | critical counter-check with a verdict |
| Weather Orchestrator | `OrchestratorResult` | synthesis, contradictions, uncertainties (no control flow) |

Agents are ADK `LlmAgent`s with `output_schema`. They receive only the facts
their task needs (`build_payload`), contain no tools and cannot write the
state. Validation, thresholds, routing and retries are code, not AI.

#### ADK workflow building blocks — IMPLEMENTED

The agent phase runs as an **ADK 2.x `Workflow` graph** (`google.adk.workflow`),
built per run from the routing decision in `app/weather_risk/adk_team_workflow.py`:

```
START → (agent_weather_data ‖ agent_weather_risk) → join_analysis → stage_analysis
      → (agent_insurance ‖ agent_claims ‖ agent_prevention) → join_impact → stage_impact
      → agent_governance → stage_review → agent_devils_advocate → stage_challenge
      → agent_orchestrator → stage_synthesis
```

| ADK building block | Use in the team |
|---|---|
| `Workflow(edges=[...])` | the graph; edges are built from the routed agents only (e.g. LOW: `START → agent_weather_data → stage_analysis → agent_orchestrator → stage_synthesis`) |
| `START` | entry node |
| `FunctionNode` `agent_<name>` | one agent call with the team's retry, timeout, schema and semantic checks (`Engine.run_agent_node`); returns the validated output as JSON, which ADK carries as **event output** |
| tuple of nodes in an edge | **fan-out**: ADK runs the agents of a stage in parallel |
| `JoinNode` `join_<stage>` | **fan-in**: waits for all agents of the stage and passes their outputs on as `{agent_<name>: output}` (only for stages with more than one agent) |
| `FunctionNode` `stage_<stage>` | receives the outputs as `node_input`, validates them again and applies them in a fixed order (`Engine.apply_stage`), fallbacks for optional agents, stop on a failed required agent, then the stage gate (`risk_quality_gate`, `fan_in`, `governance_gate`) |
| `InMemoryRunner(node=workflow)` | runs the graph in the process (`run_team_workflow`) |

The steps before the agents (input validation, weather data, data quality gate,
ML, rule-based risk, routing) and after them (final quality gate, human gate)
stay plain code in `Engine.run`. The audit has one entry `adk_workflow` with the
graph of the run.

Design decisions:

- **Not `ParallelAgent` / `SequentialAgent`**: they are deprecated in ADK 2.x in
  favour of `Workflow`.
- **Retries are the team's own (`Engine.attempt`), not ADK `RetryConfig`**: every
  attempt must appear in the state, the audit and the chat view, and a rejected
  output counts for the quality gate.
- **Data passing via ADK event output (input/output propagation)**: an agent node
  returns `{"agent", "status": "OK", "output": <JSON>}` or
  `{"agent", "status": "FAILED", "kind", "node", "message"}`; ADK hands it to the
  next node (through the `JoinNode`). There is no side channel between the nodes.
  Event outputs are plain JSON, so the stage node validates them again with the
  agent's schema (`Engine.received_output`); an output that does not match counts
  as `INVALID_AGENT_OUTPUT` and never enters the state. `Engine.store` remains the
  only way agent output enters the state. The `JoinNode` orders its dict by
  finishing time, so results are applied in the fixed stage order
  (`tests/test_adk_team_workflow.py`).
- **No shared ADK session state**: the routing facts are already in the workflow
  state that `build_payload` reads; a second copy in the ADK session would add a
  second source of truth.
- Routing with `Event(route=...)` is **not used**: the routing rules already decide
  which agents run before the graph is built, so the graph has no branches.


#### Programmatic workflow — IMPLEMENTED

Nodes (shown in the dashboard with `PENDING/RUNNING/COMPLETED/WAITING/SKIPPED/FAILED`):

1. `input_validation` → 2. `fetch_weather` (current + 24 h forecast, bounded
   retry, timeout) → 3. `data_quality_gate` → 4. `ml_assessment` (optional) →
5. `risk_assessment` (code: events and levels) → 6. `risk_router` →
7. stage *analysis* (parallel: Weather Data Analyst, Severe Weather Risk
   Agent) + `risk_quality_gate` → 8. stage *impact* (**fan-out**, parallel:
   Insurance, Claims, Prevention) + `fan_in` → 9. `governance_review` →
   10. `devils_advocate` → `governance_gate` → 11. `orchestrator_summary` →
12. `quality_gate` → 13. `human_gate`.

Default routing (`routing.DEFAULT_RULES`, highest known event level):

| Level | Agents (LLM calls) | Result |
|---|---|---|
| `LOW`, `UNKNOWN` | Weather Data Analyst (1) | information result |
| `MODERATE` | + Severe Weather Risk, Insurance, Prevention, Orchestrator (5) | analysis, no approval |
| `HIGH`, `SEVERE` | + Claims, Governance, Devil's Advocate (8) | full review, human approval |

Further rules, all in code:

- **Dynamic branching and bundling:** each event maps to analysis topics
  (e.g. `STORM` → `building_impact`, `infrastructure_impact`; `FROST` →
  `building_impact`, `personal_and_operational_impact`; `HAIL`/`HEAVY_RAIN`
  are mapped for future detectors). Topics of several simultaneous events are
  unified, so a shared topic is analysed once. The Insurance agent must cover
  exactly the planned topics and may only use matching asset classes.
- **Escalation:** the human approval gate is set for `SEVERE` and for `HIGH`
  while `WEATHER_RISK_RECOMMENDATIONS_AFFECT_CUSTOMERS=true` (default). AI
  findings can only *add* a human review (`governance_gate`), never remove one.
- **Gates:** data quality (`PASS`/`FAIL`), risk quality (semantic checks with
  `RETRY`/`FAIL`), governance (`PASS`/`HUMAN_REVIEW`), final quality
  (`PASS`/`FAIL`).
- **Semantic output checks:** an agent output that repeats a different risk
  level, exceeds the data-quality confidence cap, understates escalation,
  leaves the planned topics, reports a different ML label, claims a claims
  volume or contains invented currency amounts or percentages is rejected,
  retried, and never stored. A guard also rejects calling modelled/simulated
  data "measured" (heuristic, not proof of correctness).
- **Retry, timeouts, fallback:** at most `max_retries` retries per call, a
  timeout per attempt and a workflow timeout. Required agents that still fail
  stop the workflow (`FAILED`); the Weather Data Analyst and the Orchestrator
  have a defined fallback (code-generated summary, shown as such).
- **Error taxonomy:** `PROVIDER_UNAVAILABLE`, `PLACE_NOT_RESOLVED`,
  `INVALID_WEATHER_DATA`, `LLM_UNAVAILABLE`, `AGENT_TIMEOUT`,
  `INVALID_AGENT_OUTPUT`, `ML_MODEL_FAILURE`, `WORKFLOW_TIMEOUT`,
  `INVALID_INPUT`, `INTERNAL_ERROR`, stored in the state.
- **Human approval:** `WAITING_FOR_HUMAN_APPROVAL` → `APPROVE`, `REJECT` or
  `REQUEST_REANALYSIS`. Decisions are persisted, final and version-checked.
  A reanalysis starts a linked workflow, once. Automation level 2 (AI proposes,
  a human decides) is the default; 0 and 1 reduce the agents; level 3
  (autonomous actions) is intentionally **not implemented** and rejected.

Uncertainty vocabulary: every statement is a `FACT`, `ASSUMPTION`,
`INFERENCE`, `UNKNOWN` or `SIMULATED`. Code writes the facts and
assumptions; agents may only produce inferences, assumptions and unknowns.

#### Weather providers

- **IMPLEMENTED:** `WeatherProvider` interface (`get_current_weather`,
  `get_forecast`, `get_historical_weather`). `McpWeatherProvider` uses the weather MCP
  server (Open-Meteo, 24 hourly forecast values). The workflow depends only on
  the interface.
- **PROTOTYPE / SIMULATED:** `SimulatedWeatherProvider` returns deterministic
  scenarios (`calm`, `heat_moderate`, `heat_high`, `winter_storm`,
  `storm_severe`) for Bern, Zürich and Davos. Results are labelled
  `SIMULATED DATA` everywhere, facts are `SIMULATED`, and the confidence is
  capped at `LOW`. A provider whose data flags disagree with its declared origin
  is rejected by the quality gate. There is **no silent fallback** from real to
  simulated data.
- **NOT IMPLEMENTED:** real historical data (the interface method exists and
  returns `not_supported`).

#### Optional machine-learning model — IMPLEMENTED (no model shipped)

`WeatherRiskModel` is an interface; `JoblibWeatherRiskModel` loads a
scikit-learn-style classifier from `WEATHER_RISK_ML_MODEL_PATH`. Input
features are fixed (`ml.FEATURE_NAMES`). The prediction is stored unchanged,
shown separately and passed to the agents to *explain*; it never changes a
risk level, and an agent reporting a different label is rejected. Without a
model the node is skipped; a failing model is recorded (`ML_MODEL_FAILURE`)
and the workflow continues. Loading joblib/pickle files can execute code: use
only files you created. scikit-learn is not a declared project dependency.

#### Threshold rules

Current-condition rules are illustrative and **not professionally validated**:

| Indicator | MODERATE | HIGH |
|---|---:|---:|
| Heat | temperature ≥ 30 °C | ≥ 35 °C |
| Frost | temperature ≤ 0 °C | ≤ -10 °C |
| Sustained wind (event `STORM`) | ≥ 40 km/h | ≥ 60 km/h |

For forecast gusts the maximum of all 24 hourly values is compared with the
[MeteoSwiss wind thresholds](https://www.meteoswiss.admin.ch/weather/hazards/explanation-of-the-danger-levels/wind.html)
for low and medium altitudes: below 70 km/h `LOW`, 70–<90 `MODERATE`,
90–<110 `HIGH`, at least 110 `SEVERE`. This is an **indicative screening**
(official levels 4 and 5 are mapped to `SEVERE`) and not an official warning.
It is applied only to locations with a known elevation of 0–1000 m; otherwise
it is `UNKNOWN`. `HEAVY_RAIN`, `HAIL`, `THUNDERSTORM`, `SNOW`, `FLOOD` and
`DROUGHT` have no validated rule here and always stay `UNKNOWN`. The event level
is the highest known indicator level; the highest event level is **not** the
total risk.

#### Configuration

Install dependencies with `uv sync` and configure the Gemini credentials as in
section 4. Copy `.env.example` and set values in the untracked `.env`; never
commit secrets.

| Variable | Default | Meaning |
|---|---|---|
| `WEATHER_RISK_DEMO_TOKEN` | – (optional) | Shared demo token for the team API. **Not set: the API is open**, no token is needed. Set: every request must send it (401 otherwise) |
| `WEATHER_PROVIDER` | `mcp` | `mcp` (real Open-Meteo) or `simulated` default when a request names no source |
| `WEATHER_MCP_URL` | – | Use a running HTTP MCP server instead of the STDIO subprocess |
| `WEATHER_RISK_MAX_RETRIES` | `1` (0–3) | Retries per provider/agent call |
| `WEATHER_RISK_PROVIDER_TIMEOUT_SECONDS` | `30` | Per attempt |
| `WEATHER_RISK_AGENT_TIMEOUT_SECONDS` | `25` | Per attempt |
| `WEATHER_RISK_WORKFLOW_TIMEOUT_SECONDS` | `240` (5–280) | Whole workflow; Cloud Run allows 300 s |
| `WEATHER_RISK_AUTOMATION_LEVEL` | `2` | 0 info only, 1 analysis, 2 proposals + human decision |
| `WEATHER_RISK_APPROVAL_MIN_LEVEL` | `HIGH` | Lowest level that needs approval (`SEVERE` always does) |
| `WEATHER_RISK_RECOMMENDATIONS_AFFECT_CUSTOMERS` | `true` | Conservative assumption used by the approval rule |
| `WEATHER_RISK_ML_MODEL_PATH` | – | Optional joblib model |
| `WEATHER_RISK_MAX_REANALYSES` | `2` (0–5) | How many reanalyses a person may request for the same request (chain length) |
| `WEATHER_RISK_STORE` | `sqlite` locally, `gcs` on Cloud Run | Persistence backend |
| `WEATHER_RISK_SQLITE_PATH` | `weather_risk.sqlite3` | Local database file |
| `GOOGLE_CLOUD_STORAGE_BUCKET`, `DEFAULT_LLM_MODEL`, `GOOGLE_*` | existing | Cloud Storage bucket, model, Gemini access |

Invalid values fail loudly (HTTP 503 with a generic message) instead of being
ignored. The token is optional. **Without a token anybody who can reach the
URL can start analyses (each costs LLM calls), read stored workflows and
decide approvals**; this is fine for a local demo, but on a publicly reachable
Cloud Run service set one. Then store it in Secret Manager and inject it as
`WEATHER_RISK_DEMO_TOKEN`; never put it in `deploy/service.yaml`. Grant the
runtime service account read/write access to the bucket. SQLite is rejected on
Cloud Run (ephemeral filesystem); GCS objects live under
`weather-risk/workflows/` and use conditional writes, SQLite uses versioned
updates. Cloud Run was not deployed or tested live.

#### Start

```powershell
# local, real weather data via the STDIO MCP server (started automatically)
& .\.venv\Scripts\python.exe -m uvicorn agentic_ai_main:app --port 8000
```

Open `http://localhost:8000/`, choose **Weather Risk Management Agent** in the agent
list next to the chat and type a place, e.g. `Bern`. Above the input field choose
*Simulierte Testdaten* and a scenario for a deterministic demo, or real data. Leave
the token field (under *Erweitert*) empty unless you configured
`WEATHER_RISK_DEMO_TOKEN`. A `HIGH`/`SEVERE` run takes up to about a minute (8 LLM
calls); every step appears live in the chat. The MCP server can run in Docker as
described in the previous section.

#### Access via the agent next to the chat — IMPLEMENTED

The **Weather Risk Management KI-Agent** is registered in `AGENT_REGISTRY` exactly like
the Welcome Agent and appears in the same agent list next to the chat at `/`
(description: *"Analysiert Wetterrisiken für einen Ort und zeigt mögliche
versicherungsrelevante Auswirkungen mit menschlicher Freigabe."*). Selecting it uses
the same WebSocket action `select_agent`; the chat then greets with *"Bitte gib einen
Ort ein (z. B. Bern)."*. The registry entry has `chat_mode: "workflow"` and a fixed
`greeting`: the chat sends what the user types (a place) to the programmatic workflow
instead of to an LLM, so **no free LLM chat steers the workflow**. The app is only
reachable through this agent:

| URL | Behaviour |
|---|---|
| `/` | Chat with the agent list (Welcome, Summarizer, Weather Risk Management KI-Agent) |
| `/?agent=weather_risk_agent` | Opens the chat with the agent selected; `&workflow_id=<id>` shows a stored workflow |
| `/agents/weather-risk`, `/weather-risk`, `/static/weather_risk.html` | Old entry points: `307` redirect to `/?agent=weather_risk_agent` (with `?id=`/`?workflow_id=` → `&workflow_id=`) |
| `/agents` | Old agent overview: `307` redirect to `/` |

The separate pages `agents.html` and `weather_risk_chat.html` were removed.

#### Flow in the chat — IMPLEMENTED

**The chat is a representation, not a control.** The workflow code alone decides
order, routing, skipped steps, gates and the approval; the chat only shows validated
events derived from the workflow state.

1. The user types a place, e.g. `Bern`. The API checks it with the same rule as the
   step *Eingabe prüfen* (`team.input_problem`) **before** a run is created. An invalid
   place (e.g. `!!`, one character, control characters) gets a clear message in the
   chat (*"Ungültiger Ort. Bitte einen Schweizer Ort oder eine Postleitzahl eingeben
   … Es wurde kein Workflow gestartet."*) and no workflow is started. A well-formed but
   unknown place (e.g. `Atlantis`) gets `LOCATION_NOT_FOUND`, also without a run.
   The API sends codes (`{"code": "INVALID_PLACE", "params": {}}`); the browser
   shows the text in the selected language (see *Multilingual UI* below).
2. All steps appear top to bottom, one card each, in the order the engine runs them.
   The status changes live and is always shown as icon **and** text (German UI:
   *Wartend, Läuft, Erledigt, Übersprungen, Fehler, Freigabe nötig*). Each card has the
   name, a one- or two-line result (e.g. *"Risiko: SEVERE · Ereignisse: STORM ·
   Confidence: LOW"*, *"Relevanz: HIGH · Schadenvolumen: UNKNOWN"*, *"Verdict: MONITOR
   SITUATION"*), duration, retries if any, and collapsible *Details*: evidence,
   unknowns, confidence, a short reasoning summary (no chain-of-thought) and the data
   source.
3. AI agents are named uniformly per language (German UI: *"<Name> KI-Agent"*, e.g.
   *Weather Data Analyst KI-Agent*; English *"<Name> AI Agent"*, French *"Agent IA
   <Name>"*, Japanese *"<Name> AIエージェント"*); steps the program code executes end
   in *"(Code)"* (ja *"(コード)"*), e.g. *Wetterdaten laden (Code)*, so code and AI stay
   distinguishable. The server sends only the English base name and the step type.
4. Steps shown (engine order): Eingabe prüfen, Wetterdaten laden, Datenqualität
   prüfen, ML-Risikomodell (optional), Regelbasierte Risikobewertung,
   Routing-Entscheidung (all Code) → **parallel** Weather Data Analyst KI-Agent +
   Severe Weather Risk KI-Agent → Risiko-Qualitätsprüfung (Code) → **parallel**
   Insurance Impact, Claims Impact, Prevention & Customer Support KI-Agent →
   Ergebnisse zusammenführen (Code) → Risk & Governance KI-Agent → Devil's Advocate
   KI-Agent → Governance-Gate (Code) → Weather Orchestrator KI-Agent
   (Zusammenfassung) → Abschluss-Qualitätsprüfung (Code) → Human-Freigabe → Ergebnis.
   *Deviation from the sketch in the change request:* the routing decision runs
   **before** the two analysis agents, because it decides which agents run; the two
   analysis agents run in parallel. The chat shows the real order and does not
   reorder it.
5. The routing decision is shown under its card, e.g. *"Routing-Entscheidung (Code):
   Risiko HIGH → Vollprüfung. Ausgeführt: …. Übersprungen: …. Human-Freigabe:
   erforderlich."*. Skipped AI agents show *"Übersprungen – Risiko LOW
   (Routing-Regel)"*.
6. `FEHLER` cards show the error category, retries and the fallback, never a stack
   trace, exception text or secret.
7. Simulated runs start with the banner *SIMULATED DATA – keine realen Wetterdaten*.

#### Human approval in the chat — IMPLEMENTED

If the existing approval gate requires it (`WAITING_FOR_HUMAN_APPROVAL`), an approval
card appears at the end: summary (Weather Orchestrator KI-Agent), risk, recommended
measures (not executed), Devil's Advocate verdict, confidence / data quality, further
details (insurance and claims relevance, governance findings, unknowns), the note
*"Die KI unterstützt die Entscheidung. Es wird keine Kundenkommunikation automatisch
versendet."*, the buttons **Freigeben**, **Ablehnen**, **Neu analysieren** and an
optional comment (no personal data; e-mail addresses are rejected).

- **Freigeben** → status `APPROVED`, shown as *ABGESCHLOSSEN*, result card in the chat.
- **Ablehnen** → `REJECTED`, controlled end without measures.
- **Neu analysieren** → a new run streams into the chat and references the previous
  workflow ID; limited by `WEATHER_RISK_MAX_REANALYSES` (default 2).
- After a decision the buttons are disabled; decision, time, comment and workflow ID
  are written to the audit trail (no identity; the comment is not logged).
- Without required approval (e.g. LOW) the chat shows *"Keine menschliche Freigabe
  erforderlich (Routing-Regel: …)"* and the result directly.

**Streaming: Server-Sent Events (SSE).** The browser starts a run with
`POST /api/v1/weather-risk/team/stream` and reads the `text/event-stream` body.
SSE was chosen because the data flows one way (server → browser), it is plain HTTP
(no extra protocol as with WebSocket, works with the token header and in tests),
and, unlike polling, it needs no repeated writes or reads of the stored state. The
run itself is the unchanged `service.run_and_persist`; an optional observer
(`EventStream`) in the engine turns node changes into events. Each event is a
Pydantic model (`WorkflowEvent`), e.g.:

```json
{"workflow_id": "…", "event": "STEP_STATUS_CHANGED", "sequence": 17,
 "step_id": "weather_risk_agent", "step_name": "Severe Weather Risk",
 "step_type": "AI AGENT", "status": "COMPLETED", "started_at": "…", "finished_at": "…",
 "duration_ms": 9679, "retries": 0, "parallel_group": "analysis",
 "summary": {"code": "summary.agent_weather_risk",
             "params": {"level": "SEVERE", "events": ["STORM"], "confidence": "LOW"}},
 "text": "",
 "result": {"evidence": ["…"], "unknowns": ["…"],
            "reasoning": null, "reasoning_text": "…",
            "confidence": "LOW", "data_source": {"code": "source.agent", "params": {"…": "…"}},
            "data_status": "INFERENCE", "simulated": true},
 "error": null, "output_language": null}
```

Display texts are **not** in the event: `summary`, `message` and the approval reason
are message codes with parameters, statuses/levels/verdicts are English codes, and
`text` / `evidence` / `unknowns` / `reasoning_text` are validated agent texts in the
run's `output_language`. The browser translates codes for display.

Event types: `WORKFLOW_STARTED` (step plan), `STEP_STATUS_CHANGED`,
`ROUTING_DECISION`, `WORKFLOW_FINISHED` (approval card / final result content),
`STREAM_ERROR` (generic message). Agent content comes only from validated state
fields; an invalid agent output never reaches an event. If the browser disconnects,
the run continues and is stored; reload it with `/?agent=weather_risk_agent&workflow_id=<id>`.

#### LLM dialogue agent behind the registry entry

The registry entry still holds the ADK `LlmAgent` `weather_risk_agent`
(`app/agent_repo/weather_risk_agent/`, one tool `analyze_weather_risk` that runs the
same workflow). Because the entry has `chat_mode: "workflow"`, the chat UI **does not
send messages to this LLM agent**; it stays registered (same registration as the
Welcome Agent) and reachable over the WebSocket API only. Its `dashboard_link` points
to `/?agent=weather_risk_agent&workflow_id=<id>`.

#### API (optional header `X-Weather-Risk-Token`, required only if a token is configured)

- `POST /api/v1/weather-risk/team` with `{"place":"Bern","question":"…",
  "data_source":"simulated","scenario":"storm_severe"}` (`question`,
  `data_source` (`real`/`simulated`) and `scenario` optional);
- `POST /api/v1/weather-risk/team/stream` with the same body: checks the place first
  (invalid → `422` with a readable message, no workflow created), then runs the
  workflow and streams its events as `text/event-stream` (chat);
- `GET /api/v1/weather-risk/team/{workflow_id}` restores a stored result;
- `GET …/{workflow_id}/events` returns the chat events of a stored workflow, derived
  from its state (reload, refresh after a decision);
- `POST …/{workflow_id}/approval` with `{"action":"APPROVE","expected_version":2,"comment":"…"}`
  (`APPROVE`, `REJECT`, `REQUEST_REANALYSIS`; `comment` optional, max. 500
  characters, no e-mail addresses). Accepted **only** in status
  `WAITING_FOR_HUMAN_APPROVAL` with the current version; otherwise 409. A reanalysis
  request beyond `WEATHER_RISK_MAX_REANALYSES` returns 409. The decision, time,
  comment and workflow ID are written to the audit trail (no identity; the comment
  is not logged);
- `POST …/{workflow_id}/reanalysis` starts the linked analysis once after a request;
  `POST …/{workflow_id}/reanalysis/stream` does the same and streams it.

#### Observability and audit trail

IMPLEMENTED: every workflow stores node records (status, start/end, duration,
attempts), gate results, routing decisions, retries, errors, the model name,
agent/workflow version, LLM call count, data source and origin, risk level,
confidence, data quality and human decisions in its state (`audit`). The same
events are logged as structured `structlog` entries (`workflow.started`,
`workflow.node`, `workflow.routing`, `workflow.retry`, `workflow.finished`,
`workflow.human_decision`) with identifiers, statuses and counts only: no
credentials, prompts, model text or chain-of-thought. The audit trail is stored
with the workflow and is **not tamper-proof**; use access controls and
independent audit logging for stronger guarantees. PLANNED: metrics/dashboards
and cost tracking.

#### Security and privacy

By default the team API is **open**: no login, no token. If you set
`WEATHER_RISK_DEMO_TOKEN`, it is compared in constant time, never stored in the
workflow or browser storage, and identifies **nobody**; it is not real
authentication or authorisation (no rate limiting, no roles). Without any
protection use only a trusted local environment (HTTPS and a token for remote
use), and do not enter personal or customer data. The place,
question and weather data are sent to the configured model provider. User
text is treated as data in the prompts, which reduces but does not eliminate
prompt-injection risk. No API keys are stored in the source; all settings come
from the environment.

#### Tests

```powershell
& .\.venv\Scripts\python.exe -m pytest tests\test_weather_risk_team.py tests\test_adk_team_workflow.py tests\test_weather_risk_components.py tests\test_weather_risk_chat_view.py tests\test_weather_risk_agent.py tests\test_weather_risk.py tests\test_weather_mcp.py tests\test_summaryzer_agent.py tests\test_i18n.py tests\test_i18n_browser.py tests\test_chat_translation.py tests\test_place_search.py tests\test_place_search_browser.py --no-cov
```

`test_weather_risk_chat_view.py` tests the agent in the chat through the real app
(fake agents, simulated data), numbered after the change request: (1) the agent is
registered like the Welcome Agent, listed by `/api/v1/agents`, selectable over the
WebSocket and handled by the chat page; (2) old entry points redirect to the agent,
the old pages are gone; (3) `Bern` starts the workflow and the steps appear in the
engine order, with short results (as message codes); (4) AI agents are typed
`AI AGENT` with their English base name, code steps `CODE`/`ML`, German status labels; (5) LOW → impact agents `SKIPPED` with
the routing reason, no approval; (6) HIGH and SEVERE → parallel agents and the
approval card; (7) Freigeben → completed with decision, time and comment in the
audit trail; (8) Ablehnen → controlled end; (9) Neu analysieren → new linked run,
limit enforced; (10) invalid places → readable `422`, no workflow created. Further
tests cover agent failures (category, retry, fallback, no internals), invalid agent
output, simulated-data labels, decisions only in `WAITING_FOR_HUMAN_APPROVAL`, no
e-mail addresses in comments, and the token. The browser rendering itself is not
automatically tested (no Playwright in the project) except for the multilingual UI:
`tests/test_i18n_browser.py` drives headless Edge/Chrome over the DevTools protocol
(skipped if no such browser is installed).

Control-flow tests use `SimulatedWeatherProvider` and a fake agent runner:
no LLM and no weather API are called. `test_weather_risk_team.py` covers the
ten required cases (no data; LOW; MODERATE; HIGH with parallelism; SEVERE with
approval gate; agent failure/retry/fallback/timeouts; invalid outputs;
multiple events; rejected and approved decisions). `test_adk_team_workflow.py`
checks the ADK graph (nodes, joins, only routed agents), the parallel fan-out, the fixed
result order and the error paths. `test_weather_risk_components.py`
covers settings, providers, routing rules, gates, the ML adapter (including a
real scikit-learn model if installed), SQLite and fake-GCS concurrency, the
API (with and without a configured token), the deterministic Bern end-to-end case with
`SIMULATED DATA`, and the error case with an unknown place. A real Gemini
run is not part of the automated tests.

#### Known limitations

- Only `HEAT`, `FROST` and `STORM` are evaluated; other events are `UNKNOWN`.
  Heat, frost and sustained wind thresholds are illustrative.
- Real weather data are modelled; the gust rule is indicative and elevation-limited.
- Agent output validation catches schema and consistency errors and some
  invented-number patterns; it cannot prove factual correctness.
- Live progress is streamed only while the request is open. The run continues if
  the browser disconnects, but it runs inside the web process: if the process ends
  (restart, Cloud Run scale-in), the workflow stays `RUNNING` and must be started
  again. On Cloud Run the stream is subject to the request timeout (300 s).
- A reconnecting browser gets no missed events; it reloads the stored result with
  `/?agent=weather_risk_agent&workflow_id=<id>` after the run has finished. Chat
  history is not kept across page reloads.
- Data source and scenario are chosen above the chat input; the chat accepts only a
  place (no free question to the workflow from the chat).
- The chat shows the order the code runs: the router comes before the AI agents, and
  ML, rule-based assessment, risk quality gate and governance gate are steps of their
  own; *Quality Gate* runs after the orchestrator.
- The audit trail is not tamper-proof; there is no authentication or identity
  (the optional shared token identifies nobody).
- No historical data, insurance data, authentication provider, metrics or
  autonomous actions (automation level 3). Cloud Run/GCS not live-tested.
- Several LLM calls per analysis cost money and add latency.

#### Extension ideas — PLANNED

Validated regional rainfall/hail/thunderstorm rules and official warning feeds,
historical data provider, aggregated claims data, a real identity provider with
roles, a durable job runner (runs that survive a restart, resumable event streams),
metrics and evaluation sets, and a Playwright end-to-end test of the chat view.


### Multilingual UI (de / en / fr / ja) — IMPLEMENTED

The chat page is available in **German (default), English, French and Japanese**.
A small JSON solution, no framework, no build step.

**Selector.** Top right in the global header: flag + `DE ▾`. The list shows each language
with a flag and in its own name (endonym): *🇩🇪 Deutsch · 🇬🇧 English · 🇫🇷 Français ·
🇯🇵 日本語*. The flags are only a visual cue (de → Germany, en → United Kingdom,
fr → France, ja → Japan; a language is not a country, e.g. German and French are also
Swiss languages). They are inline SVGs in `i18n.js` (flag emojis are not rendered on
Windows) and `aria-hidden`; the endonym is the accessible text. It is a button with a listbox (`aria-haspopup`,
`aria-expanded`, `aria-label`, `aria-selected`) and works with the keyboard
(↓/↑ open and move, Home/End, Enter/Space choose, Esc/Tab close).

**Switching** takes effect immediately, without reload: every translated text is
bound to the current language (`I18n.bind`) and re-rendered. The chat history and a
running workflow stay. The choice is stored in `localStorage` (`aae.language`, inside
`try/catch` – blocked storage only means the choice lasts for this page). Start
language: stored choice → first supported browser language (`navigator.languages`)
→ German. `<html lang>` is set on every change.

**Logic vs. display.** Codes stay English everywhere – risk levels, statuses,
decisions, verdicts, data status, error categories. Routing, gates, tests and the audit
trail use only these codes; only the browser maps them to labels
(`HIGH` → *Hoch / High / Élevé / 高*, `SKIPPED` → *Übersprungen / Skipped / Ignoré /
スキップ*). The backend sends errors and hints as codes too
(`{"detail": {"code": "LOCATION_NOT_FOUND", "params": {"place": "Atlantis"}}}`).

**`output_language`.** `POST /api/v1/weather-risk/team/stream` takes
`"output_language": "de" | "en" | "fr" | "ja"` (default `de`; the chat sends the
current UI language). It is stored in `RequestInfo`, written to the audit trail
(`workflow:started … output_language=ja`) and passed to every agent in the payload.
The prompts are the same for all languages; one rule tells the agents to write free
text fields (summary, measures, evidence, unknowns …) in `output_language` and to keep
structured fields as the exact English codes. The output validation (invented numbers,
"measured" claims) knows de/en/fr/ja patterns. If the user switches language while a
result is on screen, system texts change at once and the agent texts are shown as a
validated display translation (see *Multilingual chat messages* below).
The fake LLM in the tests (`FakeRunner`) returns fixed texts in all four languages.

**Places** are accepted in all languages: *Genf / Geneva / Genève / ジュネーブ*,
*Bern / Berne / ベルン*, *Zürich / Zurich / チューリッヒ*, *Davos / ダボス*
(`simulated.PLACE_ALIASES`, `resolve_place`). The real geocoder additionally tries
fr/it/en/ja names. An unknown place gives a translated message and no workflow.

**Formatting.** `Intl` with `de-CH`, `en-GB`, `fr-CH`, `ja-JP`; times are shown in
`Europe/Zurich` (visible: *"15.01.2026, 13:00:00 (Europe/Zurich)"*), stored as
UTC/ISO. Metric units. Japanese uses a font stack with Japanese glyphs (*Noto Sans
JP*, Hiragino Sans, Yu Gothic UI, Meiryo, system-ui); long German/French texts wrap
(`overflow-wrap: anywhere`, wrapping header, button rows).

**Files**

```
app/ui/i18n/locales/de.json   # German – reference and fallback
app/ui/i18n/locales/en.json   # English
app/ui/i18n/locales/fr.json   # French
app/ui/i18n/locales/ja.json   # Japanese (です/ます form)
app/ui/js/i18n.js             # I18n: t, msg, label, agentName, bind, formatting, selector
app/ui/chat.html              # data-i18n, data-i18n-placeholder/-title/-aria-label
app/ui/js/chat.js, js/weather_risk_chat.js   # dynamic texts via I18n
```

Keys are nested and speaking (`approval.approve`, `risk.HIGH`,
`summary.skipped_routing`) and **identical in all four files** (tested). Placeholders
use `{name}`; code parameters (`level`, `status`, `verdict` …) are translated through
their label group, numbers and lists through `Intl`. A key missing in the current
language falls back to German (console warning only on localhost); a raw key is never
shown.

**Adding a language (step by step)**

1. Copy `app/ui/i18n/locales/en.json` to `<code>.json` (e.g. `it.json`) and translate
   every value; keep keys and `{placeholders}` unchanged. Fill
   `language.name.<code>` in **all** files, and `agent.pattern` (where the agent name
   goes) and `workflow.code_suffix`.
2. In `app/ui/js/i18n.js` add the code to `SUPPORTED`, its endonym to `ENDONYMS`
   and an `Intl` locale to `LOCALES` (e.g. `it: "it-CH"`).
3. In `app/weather_risk/state.py` add the code to `OutputLanguage`, and in
   `app/weather_risk/agents.py` to `LANGUAGE_NAMES`.
4. Add place name variants to `simulated.PLACE_ALIASES` and extend the language
   patterns in `app/weather_risk/outputs.py` (invented numbers, "measured").
5. Add the language to `LANGUAGES` in `tests/test_i18n.py` and a fixed text to
   `FAKE_TEXTS` in `tests/test_weather_risk_team.py`; run the tests (identical keys,
   placeholders, labels for every code).
6. Have the texts checked by a native speaker; mark uncertain ones `TODO(i18n-review)`
   in the header of `i18n.js` and in the known limitations below.

**Tests:** `tests/test_i18n.py` (identical keys and placeholders, labels for every code
the server sends, agent naming patterns, `output_language` → agents → fake text,
routing and audit identical in all languages, place variants, unknown place → code)
and `tests/test_i18n_browser.py` (selector with 4 endonyms and keyboard use, switch
keeps chat and running approval, persistence after reload, browser language ja/fr/en
and unsupported → de, agent naming de/en/fr/ja, translated levels/statuses/decisions,
date and number formats per locale).

**Status**

| Item | Status |
|---|---|
| Selector, switching without reload, persistence, browser language, `<html lang>` | **IMPLEMENTED** |
| All UI texts of the chat page, workflow cards, approval card, errors in 4 languages | **IMPLEMENTED** |
| Codes from the backend, translation in the browser | **IMPLEMENTED** |
| `output_language` → agents write free text in that language | **IMPLEMENTED** (with Gemini: prompt rule, quality not evaluated) |
| Agent texts in 4 languages in the tests | **SIMULATED** (fixed fake texts) |
| Place variants in 4 languages | **IMPLEMENTED** for simulated places, geocoder for real data |
| Review of translations by native speakers | **PLANNED** |
| Language-controlled answers of Welcome / Summarizer agents | **PLANNED** |
| RTL languages, runtime LLM translation of UI texts | **not planned** (non-goals) |

**Known limitations (i18n)**

- Translations are not reviewed by native speakers. Marked `TODO(i18n-review)` in
  `app/ui/js/i18n.js`: ja terms such as *risk.SEVERE* 「非常に高い」, *summary.agent_claims*
  「損害件数」 and the approval wording; fr *status.SKIPPED* « Ignoré », *path.\**
  « parcours … », *approval.\** « Validation humaine ».
- Technical evidence texts written by program code (gate checks, routing reasons in
  the details, data-quality findings, *unknowns* produced by code) and the code-fallback
  summary stay German; the audit trail and logs are German/English codes by design.
- How well Gemini writes French or Japanese risk texts is not evaluated; quality may
  differ by language (see the explanation document, chapter *Mehrsprachigkeit*).
- Existing results are not re-analysed on a language switch; their agent texts are
  translated for display only (see *Multilingual chat messages*).
- The Welcome and Summarizer agents (LLM chats) are not language-controlled; they
  answer in the language they are written to. Their sidebar descriptions are
  translated.
- Japanese place names exist only for the simulated places (Bern, Zürich, Davos, Genf)
  and whatever the geocoder knows.

### Multilingual chat messages — IMPLEMENTED

Every message in the chat window appears in the selected language – also the ones already
in the history. A language switch updates the whole history. Each message belongs to exactly
one category:

| Category | Examples | How it is translated |
|---|---|---|
| **A – system and flow messages** (code) | greeting, *workflow started*, steps and statuses, routing decision, *skipped – risk LOW (routing rule)*, errors, retry, fallback, SIMULATED DATA, *no human approval required*, approval card, decision confirmation with date, result frame, invalid / unknown place, *switched to …*, server errors | stored as a code with parameters, never as finished text, e.g. `{"event": "ROUTING_DECISION", "message": {"code": "message.routing_approval", "params": {"level": "HIGH", "agents": ["Insurance Impact", …]}}}` (`code` = message key). The browser renders the text from the language files on **every** display; codes in `params` go through the label mappings, times (ISO/UTC) and numbers through `Intl`. A switch re-renders them at once, **without an LLM call**. |
| **B – agent results** (LLM free text) | short result per AI agent, evidence, unknowns, reasoning text, measures, orchestrator summary, Devil's Advocate text, insurance / claims / governance texts | written in the run's `output_language`. In another UI language the browser asks for a **display translation** (below). Structured fields (risk level, confidence, verdict, event type …) stay English codes. |
| **C – user input** | the place (*Bern*, *Genève*), the approval comment | never translated, shown exactly as typed. The approval stores `ui_language` (UI language at the time of the decision) with the decision and in the audit trail. |

A new workflow always starts in the current UI language (`output_language` = UI
language); there is no automatic language detection of the input.

**Translation service** (`app/weather_risk/translation.py`):

- `TranslationService.translate_agent_result(result, source_lang, target_lang)` is a
  separate, clearly bounded step – **not a workflow run**. Risk level, routing, gates and
  the approval are not recomputed; the original agent texts in the state are never changed.
- `agent_texts(state)` collects all agent free texts of a workflow with stable keys
  (`step.<step_id>.text|evidence.<i>|unknowns.<i>|reasoning_text`,
  `outcome.summary|measures.<i>|insurance_relevance.<i>|claims_summary|governance_findings.<i>|unknowns.<i>`),
  the same keys the browser uses. Code steps and a code-fallback summary are not agent
  texts and are not translated.
- All texts of a workflow go to the translator in **one bundled call** (cost, latency).
  The prompt: translate free text only; keep codes, numbers, units, place and agent
  names; add, drop, weaken or strengthen nothing.
- **Checks after the translation:** same keys (same number of evidence / unknowns
  entries), same numbers, same codes (UPPERCASE and snake_case tokens), no empty or
  overlong text. A failed check discards the translation (`REJECTED`, problem codes
  such as `CODES_CHANGED`, `NUMBERS_CHANGED`, `KEYS_CHANGED`); the original is shown.
- **Cache:** translated and rejected results are stored per workflow and target
  language in the state (`translations.<lang>`), so the same language is never sent to the
  LLM twice; the browser also keeps them for the page. Back to the run's language shows
  the originals without any call. `UNAVAILABLE` (LLM down, timeout) is not cached: the next
  switch tries again.
- **API:** `POST /api/v1/weather-risk/team/{id}/translations` with
  `{"target_language": "fr"}` → `{status: ORIGINAL | TRANSLATED | REJECTED | UNAVAILABLE |
  DISABLED, cached, texts, version}` (`409 WORKFLOW_RUNNING` while the run is still
  running). `GET …/{id}/texts` → the agent texts per language, e.g.
  `{"outcome.summary": {"de": "…", "en": null, "fr": "…", "ja": null}}` (original in the
  run's language, otherwise a validated translation or `null`). A translation is saved with
  the workflow and raises its version; the approval card uses the latest version.
- **In the chat:** until the translation arrives the original is shown with the hint
  *"Agent-Texte werden übersetzt …"*; while the workflow still runs: *"… werden nach
  Abschluss des Workflows übersetzt."*. Translated texts carry a small badge *"Übersetzt aus
  Deutsch" / "Translated from German" / "Traduit de l'allemand" / 「ドイツ語から翻訳」*; a
  click on it shows the original (and back). Without an LLM: original + *"Übersetzung
  derzeit nicht verfügbar"*, plus the button *"In aktueller Sprache neu analysieren"*.
- **Audit trail:** the original agent texts stay in the state in the original language
  (authoritative), `output_language` is in `workflow:started`, and every translation attempt
  is an entry of category `TRANSLATION` (source and target language, time, model, number of
  texts, attempts, validation `OK` or problem codes). Logs (`workflow.translation`) carry
  only ids, languages, statuses and counts – no free text.

**LLM chat agents (Welcome, Summarizer).** Every WebSocket message carries `ui_language`;
the server appends a short response-language hint to the text sent to the agent (not to
the text the chat shows), so new answers – also the self-introduction after an agent
switch – come in the UI language. Answers already in the history are translated on a
language switch: the page sends all missing answers in one request to
`POST /api/v1/chat/translations` (`{target_language, items: [{id, text, source_language}]}`,
max. 40 texts), translated in one bundled call per source language with the same checks
(numbers, codes, entries; Markdown kept). Same badge, original by click, cache per message
and language in the page; nothing is stored on the server and logs carry counts only.

**Configuration**

| Variable | Default | Meaning |
|---|---|---|
| `CHAT_TRANSLATION_ENABLED` | `true` | `false` → status `DISABLED`, originals only |
| `CHAT_TRANSLATION_MODEL` | `DEFAULT_LLM_MODEL` | a small, fast model is enough (set it explicitly to save costs) |
| `CHAT_TRANSLATION_TIMEOUT_SECONDS` | `20` | per attempt |
| `CHAT_TRANSLATION_MAX_RETRIES` | `1` | retries after a failed or rejected attempt |

**Tests** (no LLM, fake translator): `tests/test_chat_translation.py` (one bundled call
then cache, original language without call, changed code / number / missing entry →
rejected, translator down or timeout → original + no crash, disabled, settings, comment
and `ui_language`, translation changes no code / routing / decision, no translation while
running, audit entries and originals, keys in all languages) and in
`tests/test_i18n_browser.py` the `test_chat_*` tests (system messages re-rendered at once
without a call, one call de → fr then page cache, back to de without call, badge only on
agent texts, original by click, decision confirmation with date and the comment as typed,
server cache after reload, translator unavailable, switch during a running workflow, no raw
i18n key in the chat).

| Item | Status |
|---|---|
| Category A from language files, whole history re-rendered | **IMPLEMENTED** |
| Category B display translation: service, bundling, checks, cache, badge, audit | **IMPLEMENTED** |
| Translation by an LLM in the tests | **SIMULATED** (fake translator) |
| Category C untranslated, `ui_language` of the decision | **IMPLEMENTED** |
| Welcome / Summarizer: answer in the UI language, history translated on a switch | **IMPLEMENTED** |
| Evaluation of translation quality | **PLANNED** |

**Known limitations (chat translation)**

- Translation quality is not evaluated. The checks catch changed codes, numbers and
  missing entries, **not** a changed meaning: a translation can still weaken a statement
  (e.g. "likely" → "possible") without changing a code or number. The badge and the
  original one click away are the safeguards; the original stays authoritative.
- Cost and latency: the first switch to a language costs one LLM call per workflow and
  takes a few seconds (originals are shown meanwhile); later switches come from the cache.
- Code texts with words that look like codes (UPPERCASE ≥ 3 letters) must stay identical;
  an acronym the translator translates leads to a rejected translation.
- Technical evidence texts written by program code (category A in principle, but stored
  as German text) are neither translated by the LLM (non-goal) nor yet converted to codes.
- Welcome and Summarizer answers are translated only for display and only in the page
  (cache per message and language; the server stores no chat history). How well the agent
  follows the response-language hint depends on the LLM. Server error details from the chat
  WebSocket are shown in a translated frame, the technical detail as sent.
- Chat history (other than stored workflows) is lost on a page reload.

### Place search with live suggestions (`@`) — IMPLEMENTED

With the **Weather Risk Management KI-Agent** selected, typing `@` followed by a place name
in the chat input opens a list of suggestions **directly above the input** (so an on-screen
keyboard does not cover it).

**Behaviour** (`app/ui/js/place_search.js`)

- Search from **2 characters**, **300 ms debounce**; a running request is cancelled with an
  `AbortController` as soon as typing goes on; outdated answers are ignored.
- At most **6 suggestions**: small flag, name, canton/region, country. **Swiss places first.**
  Places outside Switzerland are marked "ausserhalb der Schweiz – nicht analysierbar"
  (the real weather tool is Swiss-only).
- Only `@` typed: the **last 5 chosen places** (browser `localStorage`, key
  `aae.recentPlaces`, only name/label/coordinates – no message text).
- Mouse/touch and keyboard: `↑`/`↓` move, `Enter`/`Tab` choose (Enter does **not** send the
  message while the list is open), `Esc` closes.
- The choice is inserted as a chip token `[📍 Olten, SO]`; its coordinates are kept in the
  page. In the chat bubble the token is shown as a chip.
- No hits → "Kein Ort gefunden"; geocoder error → "Ortssuche derzeit nicht verfügbar – Ort direkt eingeben."
  – the chat stays usable and the place can still be typed as plain text.
- Accessibility: the textarea is a `combobox` (`aria-expanded`, `aria-controls`,
  `aria-autocomplete=list`, `aria-activedescendant`), the list a `listbox` with `option`s and
  `aria-selected`; loading/empty/error texts are in a `role=status` region. Touch targets ≥ 44 px.
- All texts in de/en/fr/ja (`places.*` in the locale files); the open list follows a language switch.

**Endpoint** `GET /api/v1/places/search?q=<2–60 chars>&source=real|simulated|default`
(`app/api/v1/places_router.py`)

- `real`: [Open-Meteo Geocoding API](https://open-meteo.com/en/docs/geocoding-api)
  (`language=de`, `count=10`, no key), called **by the server**, not the browser.
  Results are checked (incomplete entries skipped), Swiss places first, cut to 6,
  cached in memory (600 s, 256 queries). Errors → `503 {"code": "GEOCODING_UNAVAILABLE"}`;
  the log never contains the query text.
- `simulated`: prefix match on the simulated places and their names in all four languages,
  so a chosen suggestion always starts a simulated run (no network).
- `default`: follows `WEATHER_PROVIDER`.

Answer: `{query, source, results: [{name, admin1, admin1_code, country, country_name,
latitude, longitude, timezone, label}]}`.

**Hand-over to the agent**

The message goes to the workflow as `{place, question, locations: [{name, admin1, country,
latitude, longitude, timezone}]}` (`POST /api/v1/weather-risk/team/stream`): chip tokens
become the place name in the question, the first chosen place is the analysed `place`.
The first location is stored in `state.request.location` (validated `LocationRef`) and
noted in the `input_validation` audit entry. For a Swiss location the coordinates go to the
MCP tool `get_current_swiss_weather(place, latitude, longitude)`, which uses them to pick the
right one of several places with the same name (e.g. Wil SG / Wil ZH, within 0.1°); without
coordinates the tool still answers `ambiguous_place`.

**Tests**: `tests/test_place_search.py` (fake geocoder: CH first, labels, max 6, cache,
422 limits, 503 without query in the log, simulated suggestions, locations reach the
workflow and the audit, invalid locations 422, coordinates only for CH, MCP disambiguation)
and `tests/test_place_search_browser.py` (headless Edge: debounce = one request, flags,
keyboard, `aria-*`, chip insertion, Enter does not send, Esc, recent places, "no place
found", error hint, list above the input, language switch, mouse click → submit → place,
question and coordinates stored on the server, chip in the user bubble).

| Item | Status |
|---|---|
| `@` suggestions, debounce, abort, keyboard, mouse/touch, recent places, a11y | **IMPLEMENTED** |
| Server endpoint with Open-Meteo, CH first, cache, error code | **IMPLEMENTED** |
| Coordinates to the workflow, audit and the MCP tool (disambiguation) | **IMPLEMENTED** |
| Geocoder in the tests | **SIMULATED** (fake) |
| GeoAdmin (swisstopo) search as second source for Swiss places | **PLANNED** |
| Analysis of several places in one message | **PLANNED** |

**Known limitations (place search)**

- The weather analysis covers **Swiss places only**; foreign suggestions are shown but marked.
- Only the **first** chip is analysed; with several chips a note says so.
- Open-Meteo names come in German (`language=de`), also in the en/fr/ja UI (e.g. "Genf").
- The chip is a text token in the plain textarea (no rich-text editor): it can be edited or
  partly deleted like text; a broken token is then sent as normal text without coordinates.
  Coordinates live only in the page until the message is sent.
- The simulated source knows only the simulated places.

### Wissensbasis: Warum OKF statt Vertex AI RAG Engine — IMPLEMENTED

**Entscheidung.** Die Team-Wissensbasis liegt als Bundle im
[Open Knowledge Format v0.3](docs/okf_overview.md) in [`knowledge/`](knowledge/). Sie enthält
Richtlinien pro Dokumenttyp, Qualitätskriterien, Glossar und Ausgabeformate. Das Paket
[`okf/`](okf/) lädt und validiert sie, [`OkfToolset`](app/context/knowledge/okf_toolset.py)
gibt sie mit vier Tools an die Agents (`okf_overview`, `okf_search`, `okf_read`,
`okf_related`). Wir verwenden die Vertex AI RAG Engine dafür nicht, ebenso wenig Embeddings
oder eine Vektordatenbank.

**Kontext.** Die Wissensbasis umfasst 19 Dokumente mit 150–600 Wörtern, zusammen rund 34'000
Zeichen. Menschen schreiben und prüfen sie, und sie ändern sich selten. Die Agents sollen damit
keine Fragen über grosse fremde Bestände beantworten. Sie sollen **Regeln befolgen und die
Quelle nennen**: Der Summarizer bestimmt den Dokumenttyp, liest die passende Richtlinie und das
Format und zitiert die `doc_id`. Die Fachwörter sind eindeutig (Paper, Protokoll, Faithfulness),
und ein Dokument passt als Ganzes in den Kontext. Deshalb reicht eine Stichwortsuche, und
Chunking ist unnötig.

| Kriterium | OKF (dieses Repo) | Vertex AI RAG Engine |
|---|---|---|
| **Kosten** | Keine zusätzlichen; nur die LLM-Tokens der Tool-Aufrufe | Im Spanner-Modus (Standard) eine eigene Spanner-Instanz: Tier *Basic* (Standard) mit 100 Processing Units, Tier *Scaled* mit 1–10 Nodes, beide Enterprise Edition mit Backup. Erst Tier *Unprovisioned* „stops the billing" und löscht dabei die Daten. Dazu kommen Embedding-Modell und optional LLM-Parser und Reranker. Preise: siehe Links unten |
| **Infrastruktur** | Markdown-Dateien im Repo und im Image; nichts zu provisionieren | Korpus pro Region, `RagEngineConfig` für das Projekt, Spanner-Instanz oder Vector Search, IAM |
| **Nachvollziehbarkeit** | Jede Antwort nennt `doc_id`, Pfad und Version; die Rangfolge ist deterministisch, Treffer lassen sich in der Datei nachlesen | Chunks mit Ähnlichkeitswert; warum ein Chunk gewinnt, lässt sich kaum erklären |
| **Pflege, Versionierung** | Git (Diff, Review, PR), `log.md`, `generated`/`verified`/`status`, Validator `python -m okf.validate` | Nach jeder Änderung neu importieren; Versionierung und Review ausserhalb des Korpus |
| **Portabilität** | Offener Standard (Markdown + YAML), läuft offline und mit jedem Agent-Framework | An Google Cloud und eine Region gebunden; der *Serverless*-Modus ist Preview und nur in `us-central1` verfügbar. Dieses Projekt läuft in `europe-west3`/`-west6`, nur die RAG Engine in `us-central1` (`RAG_LOCATION`) |
| **Retrieval-Qualität** | Stichwortsuche mit IDF, Feldgewichten, Teilwörtern und leichtem Stemming: stark bei klaren Fachwörtern, schwach bei Synonymen und Umschreibungen | Semantische Suche findet Umschreibungen und skaliert auf grosse Korpora; Chunking kann Zusammenhänge zerschneiden |
| **ADK-Aufwand** | Eigener `BaseToolset` (rund 1'200 Zeilen inklusive Loader und Validator), 81 Unit-Tests ohne Cloud | Fertiges Tool `VertexAiRagRetrieval` (`google.adk.tools.retrieval`); Aufwand bei Korpus, Import und Kostenkontrolle |

Quellen (Google Cloud, Stand Dezember 2026):
[RAG Engine billing](https://docs.cloud.google.com/gemini-enterprise-agent-platform/build/rag-engine/rag-engine-billing) ·
[Deployment modes](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/rag-engine/deployment-modes) ·
[Spanner mode (Tiers)](https://docs.cloud.google.com/gemini-enterprise-agent-platform/build/rag-engine/spanner-mode) ·
[Serverless mode](https://docs.cloud.google.com/gemini-enterprise-agent-platform/build/rag-engine/serverless-mode) ·
[Spanner pricing](https://docs.cloud.google.com/spanner/pricing) ·
[Agent Platform pricing](https://cloud.google.com/gemini-enterprise-agent-platform/generative-ai/pricing).
Diese Seiten nennen selbst keine Preise, sie verweisen auf die Preisseiten. Dass die
Spanner-Instanz auch ohne Abfragen läuft und kostet, steht nicht wörtlich dort. Es folgt aus
der „fixed configuration" des Tiers Basic und daraus, dass erst *Unprovisioned* das Billing
stoppt.

> **Achtung:** Ein neues RAG-Korpus läuft ohne gewählten Modus im Spanner-Modus, also mit einer
> laufenden Spanner-Instanz. Deshalb ist die RAG Engine hinter dem Flag `RAG_ENABLED` (Standard
> `false`): Die Routen antworten mit 404, und der Handler ruft die RAG-API nie auf. Auch mit dem
> Flag legt nur ein Import ein Korpus an, nie das Öffnen des Sidebar-Tabs oder eine Suche. Für
> das Dokumentarchiv des Summarizers ergänzt die RAG Engine OKF; dieses Projekt nutzt dafür den
> Serverless-Modus ohne Spanner-Instanz, siehe
> [Vertex AI RAG Engine](#vertex-ai-rag-engine--implemented).

**Was wir aufgeben.** Die Suche versteht keine Umschreibungen. „Qualitätskriterien" findet nur
ein Kriterium, weil die Dokumente „Kriterium" schreiben. Das Modell kann das ausgleichen: mit
`doc_type="Criterion"` ohne Suchwort oder mit `okf_overview`. Die Rangfolge hängt von Tags und
Beschreibungen ab, die gepflegt werden müssen. Jede Änderung braucht einen Neustart der App, weil
der Index einmal pro Prozess geladen wird.

**Wann wechseln.**
- Der Korpus wächst über einige hundert Dokumente, oder einzelne Dokumente passen nicht mehr als
  Ganzes in den Kontext.
- Das Log zeigt oft `okf_search … hits=0` oder falsche Richtlinien, obwohl die Tags gepflegt
  sind, typischerweise bei Synonymen oder mehreren Sprachen.
- Unstrukturierte Fremdquellen (Handbücher als PDF, Wikis) kommen dazu, die niemand im
  OKF-Format pflegen will.

Dann bleibt `knowledge/` die gepflegte Quelle und wird als Import für ein RAG-Korpus genutzt.
Wegen der Kosten wählt man den Modus bewusst; *Serverless* setzt `us-central1` voraus.

**Neues Dokument hinzufügen.**
1. Datei im passenden Ordner anlegen, z. B. `knowledge/guidelines/press-release.md`. Die
   Frontmatter übernimmst du aus einer bestehenden Datei: `type`, `title`, `description`,
   `tags`, `status: draft`, `generated` und `x-aae-relations`. Jedes Ziel einer Relation auch
   im Text verlinken.
2. Eintrag in `index.md` des Ordners (`* [Titel](datei.md) - Beschreibung`) und in
   `knowledge/log.md` (neueste zuerst).
3. `python -m okf.validate --strict` muss `Result: OK` melden; danach `python -m pytest -q tests/test_okf_*.py`.
   Die Tests zählen Dokumente pro Typ; nach einem neuen Dokument diese Zahlen anpassen.
4. Nach fachlicher Prüfung `verified: [{by: "human:<name>", at: "<datum>"}]` ergänzen und
   `status: stable` setzen; App neu starten.

Details: Konventionen in [`knowledge/README.md`](knowledge/README.md), Testszenarien in
[`docs/okf_ui_scenarios.md`](docs/okf_ui_scenarios.md).

### Vertex AI RAG Engine — IMPLEMENTED

**Zweck.** OKF bleibt die Quelle für die Regeln des Teams: *wie* zusammengefasst wird. Die
Vertex AI RAG Engine hält ein **Dokumentarchiv**, also *was* durchsucht und zusammengefasst wird.
Das ist der Fall aus „Wann wechseln“ oben: unstrukturierte Fremddokumente, die niemand im
OKF-Format pflegt, und Fragen, die Passagen aus mehreren Dokumenten brauchen. Der Summarizer
bekommt dafür das Tool `rag_search` und nutzt beide zusammen. Beispiel: „Fasse die AGB
zusammen“ ruft `rag_search` für die Passagen auf und `okf_search` für die Richtlinie
„Vertrag/AGB“. Die Antwort endet mit `Archiv: <Dateien>` und `Wissensbasis: <doc_ids>`.

| Teil | Datei |
|---|---|
| Tool `rag_search` (Passagen mit Datei, URI, Score) | [`app/context/rag/rag_tools.py`](app/context/rag/rag_tools.py) |
| Korpus finden, anlegen, importieren, listen | [`app/context/rag/rag_engine_handler.py`](app/context/rag/rag_engine_handler.py) |
| Prompt-Abschnitt „Dokumentarchiv“ | `RAG_EXTENSION` in [`summaryzer_agent/prompt.py`](app/agent_repo/summaryzer_agent/prompt.py) |
| Beispielkorpus (10 fiktive Dokumente) | [`data/rag_corpus/`](data/rag_corpus/README.md) |
| Import-Skript | [`scripts/rag_import_sample_corpus.py`](scripts/rag_import_sample_corpus.py) |
| Sidebar-Tab „RAG-Dokumente“ (unter „Gedächtnis“) | `chat.html`, `chat.js` (`loadRagFiles`) |
| Tests (ohne Cloud) | [`tests/test_rag_engine.py`](tests/test_rag_engine.py), [`tests/test_rag_flag.py`](tests/test_rag_flag.py) |

**Warum ein eigenes Tool statt `VertexAiRagRetrieval`.** Das ADK-Tool hängt bei Gemini-Modellen
das *eingebaute* Retrieval an die Anfrage. Der Summarizer hat viele Function-Tools, und
eingebaute Tools laufen in diesem Repo getrennt davon (deshalb sind `google_search` und
`url_context` eigene Agenten). Ausserdem liefert das eingebaute Tool die Quellen nur als
Grounding-Metadaten. `rag_search` ruft `client.rag.retrieve_contexts` direkt auf und gibt jede
Passage mit Dateiname zurück. So kann der Agent die Quellen zitieren wie bei OKF.

**Kostenschutz.**
- `RAG_ENABLED=false` (Standard): Der Summarizer hat kein `rag_search`, sein Prompt keinen
  Archiv-Abschnitt, die Routen `/api/v1/rag/*` antworten mit 404. Der Tab zeigt, wie man RAG
  einschaltet.
- Mit `RAG_ENABLED=true` *finden* Lesen, Suchen und der Tab nur ein Korpus: `RAG_CORPUS` oder
  eines namens `agentic-ai-engineering-rag`. *Angelegt* wird es nur durch einen Import, im Skript
  sogar nur mit `--create-corpus`.

**Aktivieren und Beispielkorpus importieren.** Dieses Projekt nutzt den *Serverless*-Modus in
`us-central1`: keine Spanner-Instanz, die im Leerlauf kostet. Die Daten des Korpus liegen damit
in den USA; für den fiktiven Beispielkorpus ist das unkritisch. Einmalige Einrichtung pro Projekt:

- Vector Search API aktivieren (`gcloud services enable vectorsearch.googleapis.com`); Serverless
  legt die Vektoren in einer Vector-Search-2.0-Collection ab.
- RAG Engine in `us-central1` auf Serverless stellen (`client.rag.update_config` mit
  `RagManagedDbConfig(serverless=...)`). Die Einstellung gilt pro Projekt und Region.

```powershell
# 1. Plan ansehen (kein Cloud-Aufruf)
.\.venv\Scripts\python.exe scripts\rag_import_sample_corpus.py --dry-run --direct
# 2. In .env: RAG_ENABLED=true, RAG_LOCATION=us-central1,
#    RAG_EMBEDDING_MODEL=text-multilingual-embedding-002 (optional RAG_CORPUS=projects/.../ragCorpora/<id>)
# 3. Korpus anlegen (nur beim ersten Mal) und Dateien direkt hochladen
.\.venv\Scripts\python.exe scripts\rag_import_sample_corpus.py --create-corpus --direct
# 4. App neu starten: Summarizer -> Tab "RAG-Dokumente" listet die Dateien
```

`--direct` lädt jede Datei direkt ins Korpus. Ohne `--direct` lädt das Skript nach
`gs://<GOOGLE_CLOUD_STORAGE_BUCKET>/rag-corpus/` und importiert von dort; dafür braucht der
RAG-Service-Agent (`service-<Projektnummer>@gcp-sa-vertex-rag.iam.gserviceaccount.com`)
Leserechte auf den Bucket, sonst meldet die API irreführend „Bucket … does not belong to project“.
Das gilt auch für das Import-Feld im Tab „RAG-Dokumente“ (`POST /api/v1/rag/import` mit
`gs://`-URIs). In diesem Projekt hat der Service-Agent diese Rechte noch nicht; Importe laufen
deshalb vorerst über `--direct`. Freigabe:
`gcloud storage buckets add-iam-policy-binding gs://<BUCKET> --member=serviceAccount:service-<Projektnummer>@gcp-sa-vertex-rag.iam.gserviceaccount.com --role=roles/storage.objectViewer`.

Das Skript überspringt Dateien, die schon im Korpus sind. Ein zweiter Lauf lädt also nur nach,
was fehlt (z. B. nach einem Verbindungsabbruch). Das Embedding-Modell lässt sich nur beim Anlegen
des Korpus festlegen; für deutsche Dokumente passt `text-multilingual-embedding-002` besser als
der Standard `text-embedding-005`. Es muss in `RAG_LOCATION` verfügbar sein.

**Abschalten.** `RAG_ENABLED=false` entfernt Tool und Tab-Inhalte, stoppt aber nicht die Kosten
eines bestehenden Korpus (im Serverless-Modus nur die Vektorspeicherung, im Spanner-Modus die
ganze Instanz). Dafür in der Google Cloud Console das Korpus löschen oder das Tier der
RAG Engine auf *Unprovisioned* setzen. Das löscht alle Daten der RAG Engine im Projekt und in der
Region endgültig (Quellen siehe Tabelle oben).

**Beispielfragen an den Summarizer** (mit importiertem Korpus): „Warum startete der Pilot in
Oberdorf später?“, „Wie hoch ist die Konventionalstrafe für Meridian?“, „Was passiert mit meinen
15-Minuten-Werten?“, „Fasse den Artikel über den Föhnsturm zusammen.“

### Agent evaluation (ADK) — IMPLEMENTED

The summarizer and the weather sub-agent are evaluated with ADK's `AgentEvaluator`
(`google.adk.evaluation`). The eval cases are JSON files in the ADK EvalSet schema; you can
edit them without touching Python.

| Test | Eval set (cases) | Metrics (threshold) |
|---|---|---|
| [`tests/test_summaryzer_adk_eval.py`](tests/test_summaryzer_adk_eval.py) | [`summaryzer.evalset.json`](tests/fixtures/summaryzer_eval/summaryzer.evalset.json) (5) | `tool_trajectory_avg_score`, IN_ORDER (1.0); `rubric_based_final_response_quality_v1`, LLM judge (0.6) |
| [`tests/test_summaryzer_rouge_match_eval.py`](tests/test_summaryzer_rouge_match_eval.py) | [`summaryzer_rouge_match.evalset.json`](tests/fixtures/summaryzer_eval/summaryzer_rouge_match.evalset.json) (5) | `response_match_score`, ROUGE-1 F1 against a reference answer (0.4) |
| [`tests/test_summaryzer_semantic_match_eval.py`](tests/test_summaryzer_semantic_match_eval.py) | [`summaryzer_semantic_match.evalset.json`](tests/fixtures/summaryzer_eval/summaryzer_semantic_match.evalset.json) (5) | `final_response_match_v2`, LLM judge: same meaning as the reference (0.8) |
| [`tests/test_weather_agent_eval.py`](tests/test_weather_agent_eval.py) | [`weather_agent.evalset.json`](tests/fixtures/weather_agent_eval/weather_agent.evalset.json) (2) | `tool_trajectory_avg_score`, IN_ORDER (1.0); `rubric_based_final_response_quality_v1`, LLM judge (0.6) |

- **Trajectory:** the expected tool calls must happen in this order, with their arguments;
  extra calls (e.g. `okf_search`) are allowed.
- **Rubrics:** an LLM judge checks the answer against the case's rubrics plus one rubric for all
  cases (answer in German). The weather data is live, so the weather eval has no fixed
  reference answer.
- **ROUGE-1** measures word overlap only. A good paraphrase often scores 0.3–0.5, and wrong
  facts in similar words go unnoticed. Read it as a trend; the semantic match covers facts.
- The weather sub-agent is evaluated on its own: this way the MCP call
  `get_current_swiss_weather` and its `place` argument can be compared exactly.

**Offline checks.** Every normal pytest run checks, without LLM calls, that each eval set parses
and names only tools and parameters the agent has, and that the ROUGE and semantic sets have
reference answers.

**Running the evals.** They make **real LLM calls, which cost money** (per case 1–4 agent calls
plus 3 judge samples), and the weather eval calls the weather API. They are skipped unless
`RUN_SUMMARYZER_EVAL=1` is set. They need the usual Vertex AI settings in `.env` (ADC); the judge
uses `DEFAULT_LLM_MODEL`, so it runs in the same region.

```powershell
$env:RUN_SUMMARYZER_EVAL="1"
& .\.venv\Scripts\python.exe -m pytest tests\test_summaryzer_adk_eval.py tests\test_summaryzer_rouge_match_eval.py tests\test_summaryzer_semantic_match_eval.py tests\test_weather_agent_eval.py -v --no-cov
```

The evaluation tools are part of the `dev` dependency group (`google-adk[eval]`) and are not in the
Cloud Run image: evals run locally only.

**Running the evals in the Web UI (`adk web`).** [`adk_web/`](adk_web/) is the agents folder for
ADK's dev server. `adk_web/summaryzer_agent/agent.py` re-exports the real Summarizer as
`root_agent`, and `summaryzer_agent_core.evalset.json` next to it is a copy of
`summaryzer.evalset.json` (`tests/test_adk_web_agents.py` fails if the two differ, and checks
that `adk web` finds the app and the eval set).

```powershell
& .\.venv\Scripts\adk.exe web adk_web --port 8001
```

Open **http://127.0.0.1:8001**, select the app `summaryzer_agent`, open the **Eval** tab, select
the eval set `summaryzer_agent_core` and its cases, choose the metrics and thresholds
(`tool_trajectory_avg_score` 1.0, `rubric_based_final_response_quality_v1` 0.6) and start the run.
This costs the same LLM calls as the pytest run. Results appear in the tab and are stored in
`adk_web/summaryzer_agent/.adk/eval_history/` (git-ignored). A recorded run (5 of 5 passed):
[docs/evidence/adk-web-eval-2026-12-11.md](docs/evidence/adk-web-eval-2026-12-11.md).

## 7. Working with Claude Code

### 7.1 Chat with Claude Code

You work with Claude Code through its chat panel:

1. Open the panel (Spark icon or **✻ Claude Code** in the status bar) and type your request in the prompt box at the bottom, e.g. *"Explain how the greeting agent is wired into the FastAPI app"*
2. Press `Enter` to send and `Shift+Enter` for a new line
3. Claude answers in the chat. When it wants to edit a file or run a command, it shows the change in the chat and asks for your approval, depending on the permission mode.

Useful chat features:

- **Context:** Claude automatically sees the open file and any code you have selected in the editor. You can paste images from the clipboard into the prompt box and drag in files while holding `Shift`.
- **Several chats:** each conversation keeps its own history. Use **Open in New Tab** from the Command Palette to work on several tasks in parallel.
- **Session history:** click the **Session history** button at the top of the panel to search, resume, rename or archive earlier chats
- **Slash commands:** type `/` in the prompt box for the command menu, e.g. `/model` to switch the model, `/plan` to plan before editing, `/compact` to free up context in long chats, and `/usage` to check how much of your Pro limit you have used

### 7.2 Using Claude Code in this project

- **Reference files** with `@`, e.g. `@app/agent_repo/greeting_agent/agent.py` or `@app/` for a folder. Press `Alt+K` (macOS: `Option+K`) to insert the current selection with line numbers.
- **Permission modes** (bottom of the prompt box): **Manual** asks before every edit and command. This is a good starting point because you review each change as a side-by-side diff. **Plan** proposes a plan first and waits for your approval.
- **Shortcuts:** `Ctrl+Esc` (macOS: `Cmd+Esc`) toggles focus between the editor and Claude. `Ctrl+Shift+Esc` (macOS: `Cmd+Shift+Esc`) opens Claude in a new tab.
- **Troubleshooting:** run **Claude Code: Show Logs** from the Command Palette.

> **Note:** The extension doesn't add the `claude` command to your terminal. To use Claude Code in the integrated terminal as well, install the [standalone CLI](https://code.claude.com/docs/en/setup).
