"""Upload the sample corpus (data/rag_corpus/) to Cloud Storage and import it into the RAG Engine.

    python scripts/rag_import_sample_corpus.py --dry-run         # show the plan, no cloud call
    python scripts/rag_import_sample_corpus.py                   # import into the existing corpus
    python scripts/rag_import_sample_corpus.py --create-corpus   # also create the corpus if missing
    python scripts/rag_import_sample_corpus.py --direct          # upload straight into the corpus

By default the files go to Cloud Storage first and are imported from there; this needs the RAG
service agent (service-<project-number>@gcp-sa-vertex-rag.iam.gserviceaccount.com) to have
read access to the bucket. --direct uploads each file straight into the corpus instead (no
bucket, no IAM change).

Needs RAG_ENABLED=true. Idempotent: files whose gs:// URI or file name is already in the corpus
are skipped. A new corpus in Spanner mode (the default) starts a billed Spanner instance even
without queries, so the script creates one only with --create-corpus (see README, section
"Vertex AI RAG Engine").
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import config  # noqa: E402
from app.context.rag.rag_engine_handler import rag_engine_handler  # noqa: E402

CORPUS_DIR = ROOT / "data" / "rag_corpus"
DEFAULT_PREFIX = "rag-corpus/"
SKIPPED_FILES = frozenset({"README.md"})


@dataclass(frozen=True)
class PlannedFile:
    path: Path
    uri: str


def corpus_files(directory: Path = CORPUS_DIR) -> list[Path]:
    """The documents to import: every *.md of the directory except README.md."""
    return sorted(p for p in directory.glob("*.md") if p.name not in SKIPPED_FILES)


def plan(files: list[Path], bucket: str, prefix: str, existing: list[dict]) -> tuple[list[PlannedFile], list[PlannedFile]]:
    """Split files into (to_import, already_in_corpus) by gs:// URI or file name."""
    known = set()
    for entry in existing:
        if entry.get("source_uri"):
            known.add(entry["source_uri"])
            known.add(entry["source_uri"].rsplit("/", 1)[-1])
        if entry.get("display_name"):
            known.add(entry["display_name"])
    new, present = [], []
    for path in files:
        item = PlannedFile(path, f"gs://{bucket}/{prefix}{path.name}")
        (present if item.uri in known or path.name in known else new).append(item)
    return new, present


def upload(items: list[PlannedFile], bucket: str, prefix: str, client=None) -> None:
    """Upload the files to gs://bucket/prefix (overwrites objects of the same name)."""
    if client is None:
        from google.cloud import storage

        client = storage.Client(project=config.GOOGLE_CLOUD_PROJECT)
    target = client.bucket(bucket)
    for item in items:
        target.blob(prefix + item.path.name).upload_from_filename(
            str(item.path), content_type="text/markdown; charset=utf-8"
        )
        print(f"  hochgeladen: {item.uri}")


def main(argv: list[str] | None = None, *, handler=rag_engine_handler, storage_client=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="only show what would happen")
    parser.add_argument("--create-corpus", action="store_true", help="create the corpus if none exists (billed)")
    parser.add_argument("--bucket", default=config.GOOGLE_CLOUD_STORAGE_BUCKET, help="Cloud Storage bucket")
    parser.add_argument("--prefix", default=DEFAULT_PREFIX, help="object prefix in the bucket")
    parser.add_argument("--direct", action="store_true", help="upload straight into the corpus, without Cloud Storage")
    args = parser.parse_args(argv)
    prefix = args.prefix if args.prefix.endswith("/") else args.prefix + "/"

    files = corpus_files()
    if not files:
        print(f"Keine Dokumente in {CORPUS_DIR}.")
        return 1

    if args.dry_run:
        print(f"Dry-Run: {len(files)} Dokumente, kein Cloud-Aufruf.")
        for path in files:
            target = "RAG-Korpus (direkt)" if args.direct else f"gs://{args.bucket}/{prefix}{path.name}"
            print(f"  {path.name} -> {target}")
        print("Bereits importierte Dateien werden beim echten Lauf übersprungen.")
        if not config.RAG_ENABLED:
            print("Hinweis: RAG_ENABLED ist nicht true; der echte Lauf bricht ab.")
        return 0

    if not config.RAG_ENABLED:
        print("RAG_ENABLED ist nicht true. Setze RAG_ENABLED=true in .env (siehe README).")
        return 2

    corpus = handler.corpus_name  # lookup only, never creates
    if corpus is None and not args.create_corpus:
        print(
            "Kein RAG-Korpus gefunden. Ein neues Korpus kostet im Spanner-Modus auch ohne Abfragen.\n"
            "Mit --create-corpus anlegen oder RAG_CORPUS in .env auf ein bestehendes Korpus setzen."
        )
        return 3

    existing = asyncio.run(handler.list_files()) if corpus else []
    new, present = plan(files, args.bucket, prefix, existing)
    for item in present:
        print(f"  übersprungen (schon im Korpus): {item.path.name}")
    if not new:
        print("Nichts zu tun: alle Dokumente sind schon im Korpus.")
        return 0

    if args.direct:
        failed = 0
        for item in new:
            result = asyncio.run(handler.upload_file(str(item.path), item.path.name))
            print(f"  {item.path.name}: {result.get('status')} {result.get('message', '')}".rstrip())
            failed += result.get("status") != "ok"
        if failed:
            return 1
        print(f"Korpus: {handler.corpus_name}")
        return 0

    upload(new, args.bucket, prefix, storage_client)
    result = asyncio.run(handler.import_files([item.uri for item in new]))
    print(f"Import: {result}")
    if result.get("status") != "ok":
        return 1
    print(f"Korpus: {handler.corpus_name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
