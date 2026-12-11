#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# setup_iam.sh – One-time setup for the Cloud Run deployment.
#
# Usage (Git Bash on Windows):
#   ./scripts/setup_iam.sh                         # project from `gcloud config`
#   PROJECT_ID=my-project ./scripts/setup_iam.sh   # explicit project
#
# What this script does (idempotent, safe to run again):
#   1. Enables the required GCP APIs.
#   2. Creates the dedicated Cloud Run runtime service account
#      (agentic-ai-runtime) if it does not exist yet.
#   3. Grants that account only the roles the app needs.
#   4. Grants roles to the Cloud Build service account, if it is not the
#      Compute Engine default account (which Google gives Editor).
#
# The Artifact Registry repository is created separately (deploy/README.md,
# section 1.3).
# ---------------------------------------------------------------------------
set -euo pipefail

# ── Configurable variables ────────────────────────────────────────────────
PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null)}"
if [[ -z "${PROJECT_ID}" ]]; then
  echo "PROJECT_ID is not set and gcloud has no default project." >&2
  exit 1
fi

PROJECT_NUMBER=$(gcloud projects describe "${PROJECT_ID}" --format="value(projectNumber)")
RUNTIME_SA_NAME="${RUNTIME_SA_NAME:-agentic-ai-runtime}"
RUNTIME_SA="${RUNTIME_SA:-${RUNTIME_SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com}"
COMPUTE_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"

echo "Project:          ${PROJECT_ID}"
echo "Project number:   ${PROJECT_NUMBER}"
echo "Runtime SA:       ${RUNTIME_SA}"
echo ""

# ── 1. Enable required APIs ──────────────────────────────────────────────
echo "==> Enabling APIs ..."
APIS=(
  aiplatform.googleapis.com          # Agent Platform, formerly Vertex AI (Gemini, sessions, memory, RAG)
  storage.googleapis.com             # Cloud Storage (artifacts, RAG imports)
  run.googleapis.com                 # Cloud Run
  cloudbuild.googleapis.com          # Cloud Build CI/CD
  artifactregistry.googleapis.com    # Artifact Registry (container images)
  logging.googleapis.com             # Cloud Logging
  telemetry.googleapis.com           # OpenTelemetry export to Cloud Trace (OTEL_ENABLED=true)
)
gcloud services enable "${APIS[@]}" --project="${PROJECT_ID}"
echo ""

# ── 2. Dedicated runtime service account ─────────────────────────────────
if gcloud iam service-accounts describe "${RUNTIME_SA}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  echo "==> Runtime SA exists: ${RUNTIME_SA}"
else
  echo "==> Creating runtime SA ${RUNTIME_SA} ..."
  gcloud iam service-accounts create "${RUNTIME_SA_NAME}" \
    --display-name="Agentic AI Cloud Run runtime" \
    --project="${PROJECT_ID}"
fi
echo ""

# ── 3. Runtime service account roles (deploy/service.yaml: serviceAccountName) ─
echo "==> Granting roles to runtime SA ..."
RUNTIME_ROLES=(
  # Gemini (LLM inference), RAG retrieval
  roles/aiplatform.user
  # Agent Runtime sessions and Memory Bank (aiplatform.sessions.*, aiplatform.memories.*):
  # not part of aiplatform.user; without it the chat fails with
  # "Permission 'aiplatform.sessions.create' denied" (SESSION_BACKEND=VERTEX)
  roles/aiplatform.agentContextEditor
  # Cloud Storage – read/write artifacts
  roles/storage.objectUser
  # Structured logs
  roles/logging.logWriter
  # Traces to Cloud Trace (includes telemetry.traces.write)
  roles/cloudtrace.agent
)
for role in "${RUNTIME_ROLES[@]}"; do
  echo "  ${role}"
  gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
    --member="serviceAccount:${RUNTIME_SA}" \
    --role="${role}" \
    --condition=None \
    --quiet > /dev/null
done
echo ""

# ── 4. Cloud Build service account ───────────────────────────────────────
CLOUDBUILD_SA="${CLOUDBUILD_SA:-$(gcloud builds get-default-service-account \
  --project="${PROJECT_ID}" --format='value(serviceAccountEmail)' 2>/dev/null \
  | sed 's|.*/serviceAccounts/||')}"
echo "Cloud Build SA:   ${CLOUDBUILD_SA:-<unknown>}"

if [[ -z "${CLOUDBUILD_SA}" ]]; then
  echo "    Could not determine it; set CLOUDBUILD_SA and run again." >&2
  exit 1
elif [[ "${CLOUDBUILD_SA}" == "${COMPUTE_SA}" ]]; then
  # Newer projects build as the Compute Engine default account, which Google
  # grants roles/editor when the Compute/Run APIs are enabled. That already
  # covers pushing images and deploying; nothing to add.
  echo "    Compute Engine default account (Editor): no extra roles needed."
else
  echo "==> Granting roles to Cloud Build SA ..."
  CLOUDBUILD_ROLES=(
    roles/artifactregistry.writer   # push images
    roles/run.admin                 # deploy to Cloud Run
    roles/logging.logWriter         # build logs
  )
  for role in "${CLOUDBUILD_ROLES[@]}"; do
    echo "  ${role}"
    gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
      --member="serviceAccount:${CLOUDBUILD_SA}" \
      --role="${role}" \
      --condition=None \
      --quiet > /dev/null
  done
  # Act as the runtime account during deploy – on that account only, not project-wide.
  echo "  roles/iam.serviceAccountUser on ${RUNTIME_SA}"
  gcloud iam service-accounts add-iam-policy-binding "${RUNTIME_SA}" \
    --member="serviceAccount:${CLOUDBUILD_SA}" \
    --role="roles/iam.serviceAccountUser" \
    --project="${PROJECT_ID}" \
    --quiet > /dev/null
fi
echo ""

echo "==> Done. Roles of ${RUNTIME_SA}:"
for role in "${RUNTIME_ROLES[@]}"; do echo "    - ${role}"; done
