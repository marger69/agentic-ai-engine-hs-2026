#!/usr/bin/env bash
# Creates the GCS bucket for ADK artifacts (Lecture 4, "Add artifact service").
#
#   - region europe-west3 (Frankfurt, EU), storage class STANDARD
#     (until 2026-12-11 the bucket was <project>-agent-artifacts in europe-west6, Zurich;
#     a bucket cannot change region, so the EU bucket has the suffix -eu)
#   - uniform bucket-level access, public access prevention
#   - no soft delete (deleted objects are not billed for another 7 days)
#   - lifecycle: objects are deleted after 30 days (deploy/artifact_bucket_lifecycle.json)
#   - roles/storage.objectUser on this bucket only, for the local user and the
#     Cloud Run runtime service account (agentic-ai-runtime, see scripts/setup_iam.sh)
#
# Safe to run again: an existing bucket is only updated.
#
# Usage (Git Bash / Linux / macOS, from the repository root):
#   bash scripts/setup_artifact_bucket.sh
# Optional overrides: PROJECT_ID, REGION, ARTIFACT_BUCKET, USER_ACCOUNT, RUNTIME_SA

set -euo pipefail

PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null)}"
REGION="${REGION:-europe-west3}"
BUCKET="${ARTIFACT_BUCKET:-${PROJECT_ID}-agent-artifacts-eu}"
USER_ACCOUNT="${USER_ACCOUNT:-$(gcloud config get-value account 2>/dev/null)}"
PROJECT_NUMBER=$(gcloud projects describe "${PROJECT_ID}" --format="value(projectNumber)")
RUNTIME_SA="${RUNTIME_SA:-agentic-ai-runtime@${PROJECT_ID}.iam.gserviceaccount.com}"
LIFECYCLE_FILE="deploy/artifact_bucket_lifecycle.json"

echo "Project:    ${PROJECT_ID}"
echo "Bucket:     gs://${BUCKET} (${REGION})"
echo "User:       ${USER_ACCOUNT}"
echo "Runtime SA: ${RUNTIME_SA}"
echo ""

# ── 1. Bucket ─────────────────────────────────────────────────────────────
if gcloud storage buckets describe "gs://${BUCKET}" --project="${PROJECT_ID}" > /dev/null 2>&1; then
  echo "==> Bucket exists, updating settings ..."
  gcloud storage buckets update "gs://${BUCKET}" \
    --uniform-bucket-level-access \
    --public-access-prevention \
    --clear-soft-delete
else
  echo "==> Creating bucket ..."
  gcloud storage buckets create "gs://${BUCKET}" \
    --project="${PROJECT_ID}" \
    --location="${REGION}" \
    --default-storage-class=STANDARD \
    --uniform-bucket-level-access \
    --public-access-prevention \
    --soft-delete-duration=0
fi

# ── 2. Lifecycle: delete objects after 30 days ────────────────────────────
echo "==> Setting lifecycle (${LIFECYCLE_FILE}) ..."
gcloud storage buckets update "gs://${BUCKET}" --lifecycle-file="${LIFECYCLE_FILE}"

# ── 3. IAM on the bucket only (not project-wide) ──────────────────────────
echo "==> roles/storage.objectUser for user:${USER_ACCOUNT}"
gcloud storage buckets add-iam-policy-binding "gs://${BUCKET}" \
  --member="user:${USER_ACCOUNT}" \
  --role="roles/storage.objectUser" \
  > /dev/null

# The runtime SA is created by scripts/setup_iam.sh: skip it until then
# and run this script again afterwards.
echo "==> roles/storage.objectUser for serviceAccount:${RUNTIME_SA}"
if ! gcloud storage buckets add-iam-policy-binding "gs://${BUCKET}" \
  --member="serviceAccount:${RUNTIME_SA}" \
  --role="roles/storage.objectUser" \
  > /dev/null 2>&1; then
  echo "    WARNING: ${RUNTIME_SA} does not exist yet; skipped."
  echo "    Run scripts/setup_iam.sh first, then this script again (or set RUNTIME_SA)."
fi

echo ""
echo "Done. Put this into .env:"
echo "  ARTIFACT_SERVICE=gcs"
echo "  ARTIFACT_BUCKET=${BUCKET}"
