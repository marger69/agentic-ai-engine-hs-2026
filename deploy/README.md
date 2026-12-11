# Deployment

This guide covers deploying the application to **Cloud Run**.

Complete the local setup in the [main README](../README.md) first:

- [1. Prerequisites](../README.md#1-prerequisites)
- [2. Google Cloud Setup](../README.md#2-google-cloud-setup): project, billing limit, login, Cloud Storage bucket and Agent Platform API
- [4. Project Setup](../README.md#4-project-setup)
- [5. Configure `.env`](../README.md#5-configure-env)
- [6. Run the Application locally](../README.md#6-run-the-application-locally)

## 1. Cloud Run Deployment

The application deploys to Cloud Run as a **single-container service**:

| Container | Description | Port |
|---|---|---|
| **Main app** | FastAPI + ADK agents (uvicorn) | 8080 |

### 1.1 Architecture

```
Cloud Run instance
┌──────────────────────────────┐
│  ┌────────────────────────┐  │
│  │  Main App              │  │
│  │  (port 8080)           │  │
│  │  FastAPI + ADK agents  │  │
│  └────────────────────────┘  │
└──────────────┬───────────────┘
               │
               ▼
        Agent Platform APIs
        (Sessions, Memory Bank, RAG Engine, Gemini)
        GCS (Artifacts)
        Cloud Trace (OpenTelemetry)
```

Services the app uses on Cloud Run:

- **VertexAiSessionService**: persistent sessions that survive container restarts and scale-out (backed by Agent Runtime in `europe-west3`)
- **VertexAiMemoryBankService**: long-term agent memory (same Agent Runtime)
- **GcsArtifactService**: artifact storage in Cloud Storage
- **Gemini**: LLM inference via Gemini Enterprise Agent Platform

**Regions.** Everything that stores or processes app data runs in the EU, except the optional RAG Engine (US) and the trace storage, as long as it is not reprovisioned (see the table):

| Service | Region | Note |
|---|---|---|
| Cloud Run service `agentic-ai-engineering` | `europe-west3` (Frankfurt) | `_RUN_REGION` in `cloudbuild.yaml` |
| Cloud Build (build, logs bucket) | `europe-west3` | `--region` of `gcloud builds submit` |
| Build upload bucket `<PROJECT_ID>-cloudbuild-eu` | `europe-west3` | `--gcs-source-staging-dir`, see [1.3](#13-one-time-setup) |
| Container images (Artifact Registry) | `europe` (EU multi-region) | `_AR_LOCATION` |
| Gemini, Agent Runtime (sessions, Memory Bank) | `europe-west3` | `GOOGLE_CLOUD_LOCATION`, `MEMORY_BANK_LOCATION` |
| Memory Bank embeddings | `eu` (EU multi-region) | `EMBEDDING_LOCATION` |
| Bucket `GOOGLE_CLOUD_STORAGE_BUCKET` | `europe-west3` | |
| Artifact bucket `ARTIFACT_BUCKET` (`<PROJECT_ID>-agent-artifacts-eu`) | `europe-west3` | Until 2026-12-11 `<PROJECT_ID>-agent-artifacts` in `europe-west6` (Zurich); a bucket cannot change region |
| Cloud Logging: logs of the app, Cloud Run, Cloud Build (`_Default` route) | `europe-west3` | Log bucket `eu-default` (30 days); the `_Default` sink routes there instead of the `global` bucket `_Default` |
| Cloud Logging: audit logs (`_Required` route) | `global` | Cannot be changed for an existing project (Google-managed, 400 days); contains admin activity and system events, no app data |
| Cloud Trace (`_Trace` observability bucket) | `us` until reprovisioned | Created automatically on the first deploy. Default for new observability buckets: `europe-west3` (`gcloud observability settings`). Moving it is a one-time *reprovision* that deletes the stored traces; alternatively `OTEL_ENABLED=false` in `service.yaml` |
| RAG Engine (`RAG_ENABLED=true`, also on Cloud Run) | **`us-central1`** (USA) | Deliberate: Serverless mode exists only there and has no fixed cost; an EU corpus needs Spanner mode at ≈ USD 90+/month. The Summarizer's search text goes there |

> **Open (deferred on 2026-12-11):** the `_Trace` bucket of this project is still in `us`. Options: reprovision it once to `europe-west3` (deletes the stored traces, takes 4–5 hours; REST `projects.locations.buckets.reprovision` on `projects/<PROJECT_ID>/locations/us/buckets/_Trace`, the default location is already `europe-west3`), or set `OTEL_ENABLED=false` in `service.yaml` and redeploy, or leave it.

### 1.2 Key files

| File | Purpose |
|---|---|
| `deploy/Dockerfile` | Main app container image |
| `deploy/service.yaml` | Cloud Run service definition (Knative) |
| `deploy/cloudbuild.yaml` | Cloud Build pipeline: builds and pushes the image, then deploys it |
| `scripts/setup_iam.sh` | One-time setup: enables the APIs, creates the runtime service account and grants the IAM roles |

The image installs exactly the package versions in `uv.lock`, without the `dev` group. The ADK evaluation tools are therefore not in the image: evals run locally only.

### 1.3 One-time setup

Run these steps once per project, from the project root. The commands use bash syntax; on Windows, run them in Git Bash.

**1. Enable the APIs, create the runtime account and grant the IAM roles:**

```bash
PROJECT_ID=<PROJECT_ID> ./scripts/setup_iam.sh   # without PROJECT_ID: project from `gcloud config`
```

The script is idempotent. It enables Agent Platform, Cloud Storage, Cloud Run, Cloud Build, Artifact Registry, Cloud Logging and the Telemetry API. It then:

- creates the **runtime service account** `agentic-ai-runtime@<PROJECT_ID>.iam.gserviceaccount.com`, which `deploy/service.yaml` names as `serviceAccountName`, and grants it only what the app needs:

  | Role | For |
  |---|---|
  | `roles/aiplatform.user` | Gemini, RAG retrieval |
  | `roles/aiplatform.agentContextEditor` | Agent Runtime sessions and Memory Bank. Not part of `aiplatform.user`: without it the chat fails with `Permission 'aiplatform.sessions.create' denied` |
  | `roles/storage.objectUser` | artifacts in Cloud Storage |
  | `roles/logging.logWriter` | logs |
  | `roles/cloudtrace.agent` | traces (`OTEL_ENABLED=true`) |

- checks which account **Cloud Build** runs as. Newer projects build as the Compute Engine default account `<PROJECT_NUMBER>-compute@developer.gserviceaccount.com`. Google creates it when the Cloud Run / Compute APIs are enabled and grants it **Editor** on the project, so it needs no extra roles. For any other build account the script grants `artifactregistry.writer`, `run.admin` and `logging.logWriter`, plus `iam.serviceAccountUser` on the runtime account only.

> **Note:** The Editor role of the Compute Engine default account is broader than a build needs. To tighten it, give Cloud Build a dedicated service account with the roles above (`serviceAccount:` and `options.logging` in `cloudbuild.yaml`) and remove Editor from the default account.

**2. Create the Artifact Registry repository for the images:**

```bash
gcloud artifacts repositories create agentic-ai-engineering-hs-2026 \
  --repository-format=docker \
  --location=europe
```

`europe` is Artifact Registry's EU multi-region (image host `europe-docker.pkg.dev`). Artifact Registry does not accept `eu`, and Cloud Run accepts no multi-region at all; that is why `deploy/cloudbuild.yaml` has two substitutions: `_AR_LOCATION: europe` for the images and `_RUN_REGION: europe-west3` for Cloud Run.

**3. Create the EU bucket for the build uploads:**

`gcloud builds submit` uploads the source to a staging bucket. Without an explicit one, gcloud creates `gs://<PROJECT_ID>_cloudbuild` in the **US** multi-region. Create one in the EU instead and pass it with every build ([1.4](#14-deploy-with-cloud-build-recommended)); uploads are deleted after 30 days:

```bash
gcloud storage buckets create gs://<PROJECT_ID>-cloudbuild-eu \
  --location=europe-west3 --uniform-bucket-level-access --public-access-prevention
echo '{"rule":[{"action":{"type":"Delete"},"condition":{"age":30}}]}' > /tmp/cb_lifecycle.json
gcloud storage buckets update gs://<PROJECT_ID>-cloudbuild-eu --lifecycle-file=/tmp/cb_lifecycle.json
```

**4. Point `deploy/service.yaml` at your bucket:**

Set `GOOGLE_CLOUD_STORAGE_BUCKET` in `deploy/service.yaml` to the bucket you created in the [main README](../README.md#24-create-a-cloud-storage-bucket). `ARTIFACT_BUCKET` defaults to `<PROJECT_ID>-agent-artifacts-eu` in `europe-west3` (`scripts/setup_artifact_bucket.sh`).

**5. Keep logs and traces in the EU** (once per project, before the first deploy):

```bash
# Logs: EU log bucket, _Default route pointing to it (the _Required audit logs stay global)
gcloud logging buckets create eu-default --location=europe-west3 --retention-days=30
gcloud logging sinks update _Default \
  logging.googleapis.com/projects/<PROJECT_ID>/locations/europe-west3/buckets/eu-default
# Traces: default location of observability buckets; the _Trace bucket is created
# there on the first trace (an existing _Trace bucket keeps its location)
gcloud services enable observability.googleapis.com
gcloud observability settings update --default-storage-location=europe-west3 \
  --update-mask=defaultStorageLocation --location=global
```

Logs routed to `eu-default` appear in the Logs Explorer after *Refine scope → Storage → eu-default*; `gcloud logging read` reads them with `--bucket=eu-default --location=europe-west3 --view=_AllLogs`.

View traces in **Cloud Console → Trace → Trace explorer**. To enable telemetry locally, set `OTEL_ENABLED=true` (requires `gcloud auth application-default login`). To keep only 10 % of traces, set `OTEL_TRACES_SAMPLER_RATIO=0.1`.

### 1.4 Deploy with Cloud Build (recommended)

From the project root:

```bash
gcloud builds submit --region=europe-west3 --config deploy/cloudbuild.yaml \
  --gcs-source-staging-dir=gs://<PROJECT_ID>-cloudbuild-eu/source .
```

Add `--async` to return immediately; then follow the build with `gcloud builds describe <BUILD_ID> --region=europe-west3` or in the Console link gcloud prints.

Cloud Build runs in Google Cloud, so you don't need Docker locally. The pipeline:

1. Builds the image from `deploy/Dockerfile` and tags it with the build ID and `latest`
2. Pushes both tags to Artifact Registry: `europe-docker.pkg.dev/<PROJECT_ID>/agentic-ai-engineering-hs-2026/agentic-ai-engineering-hs-2026`
3. Fills in the project ID in `deploy/service.yaml`, replaces its `image:` line with the image of this build (build ID tag), and deploys a new Cloud Run revision in `europe-west3`

The service stays **private** (IAM authentication); see [1.6](#16-public-access) to open it.

`gcloud builds submit` uploads your local files, including uncommitted changes. Files listed in `.gitignore`, such as `.env` and `.venv`, are not uploaded. With `--gcs-source-staging-dir` the upload stays in the EU bucket from [1.3](#13-one-time-setup). Without the flag, gcloud creates `gs://<PROJECT_ID>_cloudbuild` in the US and stores the source code there. The build logs go to `gs://<PROJECT_NUMBER>-europe-west3-cloudbuild-logs` (region of the build).

### 1.5 Deploy manually (step by step)

This requires Docker running locally.

**1. Let Docker push to Artifact Registry** (once):

```bash
gcloud auth configure-docker europe-docker.pkg.dev
```

**2. Build and push the image** with a unique tag, so Cloud Run sees a change and creates a new revision:

```bash
TAG=$(date +%Y%m%d-%H%M%S)
IMAGE=europe-docker.pkg.dev/<PROJECT_ID>/agentic-ai-engineering-hs-2026/agentic-ai-engineering-hs-2026:$TAG
docker build -t "$IMAGE" -f deploy/Dockerfile .
docker push "$IMAGE"
```

**3. Deploy the service.** `deploy/service.yaml` contains the placeholder `PROJECT_ID`. Write a copy with your project ID and the image filled in, so the file in the repository stays unchanged:

```bash
sed -e "s|PROJECT_ID|<PROJECT_ID>|g" -e "s|image: .*|image: $IMAGE|" deploy/service.yaml > /tmp/service.yaml
gcloud run services replace /tmp/service.yaml --region europe-west3
```

### 1.6 Public access

Cloud Run requires IAM authentication by default: the URL answers **403 Forbidden** to everyone without a valid token. Neither Cloud Build nor `service.yaml` changes that, so the service is private after every deploy.

To open the chat UI to everyone, grant `allUsers` the Cloud Run Invoker role once:

```bash
gcloud run services add-iam-policy-binding agentic-ai-engineering \
  --region europe-west3 \
  --member="allUsers" \
  --role="roles/run.invoker"
```

> **Note:** The chat has no login. Anyone with the URL can then use the agents, and the Gemini calls are billed to your project. `deploy/service.yaml` caps the service at 3 instances, and the budget alert from the [main README](../README.md#22-set-a-gcp-billing-limit) notifies you as spending grows.

To make it private again:

```bash
gcloud run services remove-iam-policy-binding agentic-ai-engineering \
  --region europe-west3 \
  --member="allUsers" \
  --role="roles/run.invoker"
```

### 1.7 Verify the deployment and open the UI

Get the service URL:

```bash
gcloud run services describe agentic-ai-engineering \
  --region europe-west3 \
  --format="value(status.url)"
```

The chat UI is served by the same FastAPI container at the root path (`/`). No separate frontend deployment is needed. When the page is served over `https://`, the WebSocket switches to `wss://` and connects back to the same Cloud Run host.

**Private service (default): open it through the Cloud Run proxy:**

```bash
gcloud run services proxy agentic-ai-engineering \
  --region europe-west3 \
  --port 8080
```

Then open **http://localhost:8080** in your browser. The proxy adds your IAM token to every request. On first use gcloud installs the `cloud-run-proxy` component; run the command once in an interactive terminal, because the install fails in non-interactive mode ("Cannot use bundled Python installation to update Google Cloud CLI in non-interactive mode").

**Without the proxy** (scripts, curl), send your identity token:

```bash
TOKEN=$(gcloud auth print-identity-token)
curl -H "Authorization: Bearer $TOKEN" https://<SERVICE_URL>/health
```

The WebSocket accepts the same header (`wss://<SERVICE_URL>/api/v1/ws/chat`).

**Public service** ([1.6](#16-public-access)): open `https://<SERVICE_URL>/` directly.

**Check the logs** for errors after a deploy:

```bash
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="agentic-ai-engineering" AND severity>=WARNING' \
  --freshness 15m --limit 30
```

### 1.8 Environment variables

**Set in `deploy/service.yaml`:**

The service runs as `agentic-ai-runtime@PROJECT_ID.iam.gserviceaccount.com` (`serviceAccountName`, see [1.3](#13-one-time-setup)).

| Variable | Value | Description |
|---|---|---|
| `GOOGLE_CLOUD_PROJECT` | `PROJECT_ID` | GCP project ID; the placeholder is replaced at deploy time |
| `GOOGLE_CLOUD_LOCATION` | `europe-west3` | Region for Gemini, Sessions and Memory Bank (RAG Engine: `RAG_LOCATION`, defaults to this) |
| `GOOGLE_CLOUD_STORAGE_BUCKET` | `agentic-ai-eng-515514` | General GCS bucket (yours: see [1.3](#13-one-time-setup)); fallback for `ARTIFACT_BUCKET` |
| `ARTIFACT_SERVICE` | `gcs` | ADK artifact service: `gcs` or `memory` (default without the variable) |
| `ARTIFACT_BUCKET` | `PROJECT_ID-agent-artifacts-eu` | Bucket for ADK artifacts (`europe-west3`), created by `scripts/setup_artifact_bucket.sh` |
| `GOOGLE_GENAI_USE_ENTERPRISE` | `TRUE` | Call Gemini through Agent Platform (not the AI Studio API) |
| `MEMORY_BANK_LOCATION` | `europe-west3` | Region for Agent Runtime (sessions + memory) |
| `LOG_LEVEL` | `INFO` | Minimum log level |
| `DEFAULT_AGENT_ID` | `greeting_agent` | Agent used when a new connection starts |
| `DEFAULT_LLM_MODEL` | `gemini-3.5-flash` | Gemini model for agent LLM calls |
| `SESSION_BACKEND` | `VERTEX` | Persistent sessions in Agent Runtime |
| `RAG_ENABLED` | `true` | RAG Engine: `rag_search` tool of the Summarizer and routes `/api/v1/rag/*`; `false` switches both off (404) |
| `RAG_LOCATION` | `us-central1` | Region of the RAG Engine (Serverless mode only exists there) |
| `RAG_EMBEDDING_MODEL` | `text-multilingual-embedding-002` | Embedding model of a corpus created by an import |
| `RAG_CORPUS` | *(empty)* | RAG corpus resource name, used only with `RAG_ENABLED=true`; empty means the app reuses the corpus with its display name (only an import creates one) |
| `AGENT_ENGINE_ID` | *(empty)* | Agent Runtime resource ID; empty means the app reuses the runtime named `agentic-ai-engineering-memory`, or creates it if none exists |
| `OTEL_ENABLED` | `true` | Export traces to Cloud Trace |
| `OTEL_TRACES_SAMPLER_RATIO` | `1.0` | Share of requests that are traced |

**Not set in `deploy/service.yaml`**, so the app's defaults from `app/config.py` apply. To change one, add it to the `env:` list in `deploy/service.yaml`:

| Variable | Default | Description |
|---|---|---|
| `EMBEDDING_MODEL` | `gemini-embedding-2` | Embedding model for Memory Bank |
| `EMBEDDING_LOCATION` | `eu` | Endpoint for the Memory Bank embedding model (EU multi-region) |
