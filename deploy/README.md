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

- **VertexAiSessionService**: persistent sessions that survive container restarts and scale-out (backed by Agent Runtime in `eu`)
- **VertexAiMemoryBankService**: long-term agent memory (same Agent Runtime)
- **GcsArtifactService**: artifact storage in Cloud Storage
- **Gemini**: LLM inference via Gemini Enterprise Agent Platform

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

**3. Create the EU bucket for the Cloud Build source upload:**

```bash
gcloud storage buckets create gs://<PROJECT_ID>-cloudbuild-eu \
  --project=<PROJECT_ID> \
  --location=europe-west3 \
  --uniform-bucket-level-access
```

`gcloud builds submit` uploads the source to this bucket (`--gcs-source-staging-dir`, see [1.4](#14-deploy-with-cloud-build-recommended)). Without that flag gcloud creates `gs://<PROJECT_ID>_cloudbuild` in the US and stores the upload there.

**4. Point `deploy/service.yaml` at your bucket:**

Set `GOOGLE_CLOUD_STORAGE_BUCKET` in `deploy/service.yaml` to the bucket you created in the [main README](../README.md#24-create-a-cloud-storage-bucket). `ARTIFACT_BUCKET` defaults to `<PROJECT_ID>-agent-artifacts` (`scripts/setup_artifact_bucket.sh`).

View traces in **Cloud Console → Trace → Trace explorer**. What the project records in Cloud Logging, Monitoring, Trace and the Audit Logs, with findings: [docs/observability.md](../docs/observability.md). To enable telemetry locally, set `OTEL_ENABLED=true` (requires `gcloud auth application-default login`). To keep only 10 % of traces, set `OTEL_TRACES_SAMPLER_RATIO=0.1`.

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

The pipeline does not change who may call the service. A new service is **private** (IAM authentication); public access is an IAM binding you set once by hand and that stays across deploys, see [1.6](#16-public-access).

`gcloud builds submit` uploads your local files, including uncommitted changes. Files listed in `.gitignore`, such as `.env` and `.venv`, are not uploaded. Cloud Build stores the upload in `gs://<PROJECT_ID>-cloudbuild-eu/source` (bucket from [1.3](#13-one-time-setup), step 3). If you leave out `--gcs-source-staging-dir`, gcloud instead creates the bucket `gs://<PROJECT_ID>_cloudbuild` in the US on the first build and uploads there.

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

Cloud Run requires IAM authentication by default: the URL answers **403 Forbidden** to everyone without a valid token. Neither Cloud Build nor `service.yaml` changes who may call the service: a new service is private, and a binding set below stays in place across deploys.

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

**Current deployment:** **https://agentic-ai-engineering-kmziposh7a-ey.a.run.app**

| | |
|---|---|
| Project / region | `agentic-ai-engineering-515514` / `europe-west3` |
| Service | `agentic-ai-engineering` |
| Revision | `agentic-ai-engineering-00005-c4z`, ready since 2026-12-11 13:54 UTC |
| Access | public: `allUsers` has `roles/run.invoker` ([1.6](#16-public-access)) |
| Checked | 2026-12-11: `GET /` returns HTTP 200; the first request after idle takes longer (cold start, `minScale: 0`) |

Get the service URL for your own project:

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
| `ARTIFACT_BUCKET` | `PROJECT_ID-agent-artifacts` | Bucket for ADK artifacts, created by `scripts/setup_artifact_bucket.sh` |
| `GOOGLE_GENAI_USE_ENTERPRISE` | `TRUE` | Call Gemini through Agent Platform (not the AI Studio API) |
| `MEMORY_BANK_LOCATION` | `europe-west3` | Region for Agent Runtime (sessions + memory) |
| `LOG_LEVEL` | `INFO` | Minimum log level |
| `DEFAULT_AGENT_ID` | `greeting_agent` | Agent used when a new connection starts |
| `DEFAULT_LLM_MODEL` | `gemini-3.5-flash` | Gemini model for agent LLM calls |
| `SESSION_BACKEND` | `VERTEX` | Persistent sessions in Agent Runtime |
| `RAG_ENABLED` | `false` | RAG Engine routes `/api/v1/rag/*`; off, they return 404 and no corpus is created |
| `RAG_CORPUS` | *(empty)* | RAG corpus resource name, used only with `RAG_ENABLED=true`; empty means the app reuses the corpus with its display name (only an import creates one) |
| `AGENT_ENGINE_ID` | *(empty)* | Agent Runtime resource ID; empty means the app reuses the runtime named `agentic-ai-engineering-memory`, or creates it if none exists |
| `OTEL_ENABLED` | `true` | Export traces to Cloud Trace |
| `OTEL_TRACES_SAMPLER_RATIO` | `1.0` | Share of requests that are traced |

**Not set in `deploy/service.yaml`**, so the app's defaults from `app/config.py` apply. To change one, add it to the `env:` list in `deploy/service.yaml`:

| Variable | Default | Description |
|---|---|---|
| `EMBEDDING_MODEL` | `gemini-embedding-2` | Embedding model for Memory Bank |
| `EMBEDDING_LOCATION` | `eu` | Endpoint for the Memory Bank embedding model (EU multi-region) |
| `RAG_EMBEDDING_MODEL` | `text-embedding-005` | Embedding model used when the RAG corpus is created |
