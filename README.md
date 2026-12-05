# Agentic AI Engineering

This guide walks you through setting up a GCP account, the Google Cloud CLI, and the agentic AI application that we will extend throughout the lecture. Follow all steps in order. By the end you will have the application running locally — a greeting agent will be ready to answer your questions and help you prepare for the upcoming sessions.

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

`uv sync` also installs the `dev` dependency group: pytest and the ADK evaluation tools. The Cloud Run image doesn't include them.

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

### Summarize text and documents

Select **Summarizer Agent** in the sidebar. Paste text into the chat or attach
one document using the paperclip button, optionally adding instructions. Send
with Enter; use Shift+Enter for a new line. Supported uploads are UTF-8 `.txt`
and `.md` files and text-based `.pdf` files, up to 2 MiB and 200,000 extracted
characters; PDFs are limited to 50 pages. Scanned PDFs requiring OCR and
password-protected PDFs are not supported.

The document text is sent to the configured model for summarization. Uploads
are not saved as artifacts, and this agent's conversation is kept only in the
server's memory for the lifetime of the WebSocket connection, including on
Cloud Run. Disconnecting or starting a new session discards the conversation.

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

### Weather Risk Intelligence Team (demonstrator)

Status legend used in this section and in `FHNW_SYSTEM_EXPLANATION.md`:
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
critical reflection) is in [FHNW_SYSTEM_EXPLANATION.md](FHNW_SYSTEM_EXPLANATION.md).

#### Architecture — IMPLEMENTED

Principle: **code controls the workflow, AI agents perform specialised
reasoning.** Everything about order, routing, parallelism, retries, timeouts,
quality gates, validation and the human gate is ordinary Python.

```
Browser dashboard (app/ui/weather_risk.html)
  -> FastAPI router (app/api/v1/weather_risk_router.py): optional token check, persistence
    -> workflow engine (app/weather_risk/team.py): nodes, stages, gates, retry, timeout
         |- WeatherProvider (provider.py): MCP/Open-Meteo or simulated.py
         |- rule-based events and thresholds (events.py), routing rules (routing.py)
         |- optional ML model (ml.py)
         |- 8 AI agents via ADK (agents.py) with validated outputs (outputs.py, gates.py)
         '- state + audit (state.py) -> SQLite or Cloud Storage (storage.py)
```

| Module (`app/weather_risk/`) | Responsibility |
|---|---|
| `team.py` | The programmatic workflow (`analyze_team`), human decisions |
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

Open `http://localhost:8000/static/weather_risk.html` (or the **Weather Risk
Management Agent** link), choose *Simulierte Testdaten* and a scenario for a deterministic
demo, or real data. Leave the token field empty unless you configured
`WEATHER_RISK_DEMO_TOKEN`. The analysis is one request and takes
up to about a minute for `HIGH`/`SEVERE` (8 LLM calls); the dashboard shows node
statuses after completion, not live progress. Keep the workflow ID to reload a
result. The MCP server can run in Docker as described in the previous section.

#### Chat agent: Weather Risk Management Agent

The same workflow is available in the chat: select **Weather Risk Management
Agent** in the sidebar and ask, for example, *"Analysiere das Wetterrisiko in
Bern"* (add *"mit simulierten Daten, Szenario Sturm"* for a deterministic
demo). The chat agent (`app/agent_repo/weather_risk_agent/`) is a thin
dialogue layer with **one tool**, `analyze_weather_risk`, which runs the
code-controlled workflow, stores it (like the dashboard) and returns a compact
result that the agent explains. It cannot decide anything: a required
approval stays with a person, who follows the `dashboard_link` in the answer
(`/static/weather_risk.html?id=<workflow id>`) to approve, reject or request a
reanalysis. It uses real data by default and simulated data only if you ask for
it; simulated results are labelled `SIMULATED DATA`. One request runs the whole
workflow (up to about a minute, several model calls). If the result cannot be
stored it is still shown, but it cannot be approved. Chat conversations are
not part of the workflow audit trail.

#### API (optional header `X-Weather-Risk-Token`, required only if a token is configured)

- `POST /api/v1/weather-risk/team` with `{"place":"Bern","question":"…",
  "data_source":"simulated","scenario":"storm_severe"}` (`question`,
  `data_source` (`real`/`simulated`) and `scenario` optional);
- `GET /api/v1/weather-risk/team/{workflow_id}` restores a stored result;
- `POST …/{workflow_id}/approval` with `{"action":"APPROVE","expected_version":2}`
  (`APPROVE`, `REJECT`, `REQUEST_REANALYSIS`); stale or repeated decisions return 409;
- `POST …/{workflow_id}/reanalysis` starts the linked analysis once after a request.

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
& .\.venv\Scripts\python.exe -m pytest tests\test_weather_risk_team.py tests\test_weather_risk_components.py tests\test_weather_risk_agent.py tests\test_weather_risk.py tests\test_weather_mcp.py tests\test_summaryzer_agent.py --no-cov
```

Control-flow tests use `SimulatedWeatherProvider` and a fake agent runner:
no LLM and no weather API are called. `test_weather_risk_team.py` covers the
ten required cases (no data; LOW; MODERATE; HIGH with parallelism; SEVERE with
approval gate; agent failure/retry/fallback/timeouts; invalid outputs;
multiple events; rejected and approved decisions). `test_weather_risk_components.py`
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
- No live per-node progress (a background task would be throttled on Cloud Run);
  an interrupted workflow stays `RUNNING` and must be started again.
- The audit trail is not tamper-proof; there is no authentication or identity
  (the optional shared token identifies nobody).
- No historical data, insurance data, authentication provider, metrics or
  autonomous actions (automation level 3). Cloud Run/GCS not live-tested.
- Several LLM calls per analysis cost money and add latency.

#### Extension ideas — PLANNED

Validated regional rainfall/hail/thunderstorm rules and official warning feeds,
historical data provider, aggregated claims data, a real identity provider with
roles, live progress via an external job runner, metrics and evaluation sets.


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
