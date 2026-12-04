"""Durable versioned workflow documents with optimistic concurrency."""

import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from google.api_core.exceptions import NotFound, PreconditionFailed
from google.cloud import storage


class StoreConflict(Exception):
    pass


class StoreNotFound(Exception):
    pass


class Store(Protocol):
    def create(self, document: dict[str, Any]) -> None: ...
    def get(self, workflow_id: str) -> dict[str, Any]: ...
    def update(self, document: dict[str, Any], expected_version: int) -> None: ...


def _id(value: str) -> str:
    return str(UUID(value))


def _encode(document: dict[str, Any]) -> str:
    return json.dumps(document, ensure_ascii=False, allow_nan=False)


class SQLiteStore:
    def __init__(self, path: str):
        self.path = str(Path(path))
        with self._connect() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS workflows "
                "(id TEXT PRIMARY KEY, version INTEGER NOT NULL, document TEXT NOT NULL)"
            )

    def _connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def create(self, document: dict[str, Any]) -> None:
        try:
            with self._connect() as db:
                db.execute(
                    "INSERT INTO workflows VALUES (?, ?, ?)",
                    (_id(document["workflow_id"]), document["version"], _encode(document)),
                )
        except sqlite3.IntegrityError as exc:
            raise StoreConflict("Workflow already exists") from exc

    def get(self, workflow_id: str) -> dict[str, Any]:
        with self._connect() as db:
            row = db.execute(
                "SELECT document FROM workflows WHERE id = ?", (_id(workflow_id),)
            ).fetchone()
        if row is None:
            raise StoreNotFound(workflow_id)
        return json.loads(row[0])

    def update(self, document: dict[str, Any], expected_version: int) -> None:
        if document["version"] != expected_version + 1:
            raise ValueError("Invalid next version")
        with self._connect() as db:
            cursor = db.execute(
                "UPDATE workflows SET version = ?, document = ? WHERE id = ? AND version = ?",
                (document["version"], _encode(document), _id(document["workflow_id"]), expected_version),
            )
            if cursor.rowcount != 1:
                raise StoreConflict("Workflow changed or does not exist")


class GCSStore:
    def __init__(self, bucket: str, client=None):
        if not bucket:
            raise ValueError("GOOGLE_CLOUD_STORAGE_BUCKET is required")
        self.bucket = (client or storage.Client()).bucket(bucket)

    def _blob(self, workflow_id: str):
        return self.bucket.blob(f"weather-risk/workflows/{_id(workflow_id)}.json")

    def create(self, document: dict[str, Any]) -> None:
        try:
            self._blob(document["workflow_id"]).upload_from_string(
                _encode(document), content_type="application/json", if_generation_match=0
            )
        except PreconditionFailed as exc:
            raise StoreConflict("Workflow already exists") from exc

    def _read(self, workflow_id: str):
        blob = self._blob(workflow_id)
        try:
            blob.reload()
            generation = blob.generation
            data = blob.download_as_bytes(if_generation_match=generation)
        except NotFound as exc:
            raise StoreNotFound(workflow_id) from exc
        except PreconditionFailed as exc:
            raise StoreConflict("Workflow changed while reading") from exc
        return json.loads(data), generation

    def get(self, workflow_id: str) -> dict[str, Any]:
        return self._read(workflow_id)[0]

    def update(self, document: dict[str, Any], expected_version: int) -> None:
        if document["version"] != expected_version + 1:
            raise ValueError("Invalid next version")
        current, generation = self._read(document["workflow_id"])
        if current["version"] != expected_version:
            raise StoreConflict("Workflow changed")
        try:
            self._blob(document["workflow_id"]).upload_from_string(
                _encode(document), content_type="application/json",
                if_generation_match=generation,
            )
        except PreconditionFailed as exc:
            raise StoreConflict("Workflow changed") from exc


def configured_store() -> Store:
    backend = os.getenv("WEATHER_RISK_STORE", "gcs" if os.getenv("K_SERVICE") else "sqlite").lower()
    if backend == "sqlite":
        if os.getenv("K_SERVICE"):
            raise ValueError("SQLite is not durable on Cloud Run; use GCS")
        return SQLiteStore(os.getenv("WEATHER_RISK_SQLITE_PATH", "weather_risk.sqlite3"))
    if backend == "gcs":
        return GCSStore(os.getenv("GOOGLE_CLOUD_STORAGE_BUCKET", ""))
    raise ValueError("WEATHER_RISK_STORE must be sqlite or gcs")
