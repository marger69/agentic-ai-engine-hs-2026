# Artifact Service (Lecture 4, Hands-on „Add artifact service“)

Stand: `google-adk` **2.15.0** (aus `uv.lock`; `pyproject.toml` verlangt `>=2.14.1`). Alle
ADK-Angaben sind im installierten Quellcode geprüft; Pfade sind relativ zu
`site-packages/google/adk/`.

## 1. Überblick

Ein **Artifact** ist in ADK eine benannte, versionierte Datei ausserhalb des Session-State: ein
`google.genai.types.Part` mit `inline_data` (Bytes + MIME-Type) oder `text`. Jedes Speichern
unter demselben Namen erzeugt eine neue Version (0, 1, 2 …); Laden ohne Version liefert die
neueste. Der Runner bekommt einen `BaseArtifactService`; Tools greifen über `ToolContext` zu.

In diesem Projekt:

| Was | Wo |
|---|---|
| Hochgeladene Dateien (TXT/MD/PDF) der Dokument-Agents | Session-Artifact, Name = bereinigter Dateiname |
| Gespeicherte Zusammenfassungen (`save_document`) | Session- oder User-Artifact, `.md` oder `.pdf` |
| Anzeige und Download | Tab **Artefakte** in der UI (`GET /api/v1/artifacts`, `/artifacts/download`) |

## 2. Bucket einrichten

```bash
bash scripts/setup_artifact_bucket.sh      # Git Bash / Linux / macOS, aus dem Repo-Root
```

Das Skript (wiederholbar) legt `gs://<projekt-id>-agent-artifacts-eu` an:

- Region `europe-west3` (Frankfurt, EU), Storage-Klasse `STANDARD`. Bis 2026-12-11 lag der
  Bucket als `<projekt-id>-agent-artifacts` in `europe-west6` (Zürich); ein Bucket kann die
  Region nicht wechseln, daher der neue Name
- Uniform bucket-level access, Public Access Prevention `enforced`
- **Soft Delete aus** (sonst werden gelöschte Objekte 7 Tage weiter verrechnet)
- Lifecycle: Objekte werden nach **30 Tagen** gelöscht (`deploy/artifact_bucket_lifecycle.json`)
- `roles/storage.objectUser` **nur auf dem Bucket** für den eigenen gcloud-Account und den
  Cloud-Run-Service-Account (`<PROJECT_NUMBER>-compute@…`). Existiert der Service-Account noch
  nicht (Cloud Run nicht aktiviert), wird er übersprungen – nach dem ersten Deployment das
  Skript erneut ausführen.

`roles/storage.objectUser` genügt: `GcsArtifactService.__init__` ruft nur
`storage_client.bucket(name)` auf, nicht `get_bucket()` (`artifacts/gcs_artifact_service.py:125`).
Hinweis: `scripts/setup_iam.sh` gibt dem Runtime-SA `storage.objectUser` zusätzlich projektweit
(für den RAG-Import aus anderen Buckets).

Prüfen:

```bash
gcloud storage buckets describe gs://<bucket> --format="yaml(location,lifecycle_config,soft_delete_policy)"
gcloud storage ls -r gs://<bucket>/
```

## 3. Konfiguration

| Variable | Default | Bedeutung |
|---|---|---|
| `ARTIFACT_SERVICE` | `memory` | `memory`: `InMemoryArtifactService` (ohne GCP, weg nach Neustart). `gcs`: `GcsArtifactService` |
| `ARTIFACT_BUCKET` | – | Bucket für `gcs`; Fallback `GOOGLE_CLOUD_STORAGE_BUCKET` |

Der Bucket-Name kommt nur aus der Umgebung, Credentials nur aus ADC
(`gcloud auth application-default login` lokal, Service-Account auf Cloud Run).
`deploy/service.yaml` setzt `ARTIFACT_SERVICE=gcs` und `ARTIFACT_BUCKET=PROJECT_ID-agent-artifacts-eu`.
Unit-Tests laufen immer mit `memory` (`tests/conftest.py`).

Code: `create_artifact_service()` und `ArtifactServiceHandler` in
`app/context/artifacts/artifact_service_handler.py`; der Handler-Singleton geht an jeden
`Runner` (`AgentTeamHandler._build_runner`), an den Upload-Pfad und an die Artifact-API.

## 4. Scoping und Pfade im Bucket

| Scope | Dateiname | Pfad im Bucket |
|---|---|---|
| Session | `bericht.pdf` | `{agent}_app/{user_id}/{session_id}/bericht.pdf/{version}` |
| User | `user:bericht.pdf` | `user_documents/{user_id}/user/user:bericht.pdf/{version}` |

ADK legt `user:`-Artifacts unter `{app_name}/{user_id}/user/…` ab
(`artifacts/gcs_artifact_service.py:235`). Da jeder Agent hier eine eigene App ist, wären
Dokumente, die „Summarizer + Critique“ für später speichert, im „Summarizer“ unsichtbar.
`SharedUserScopeArtifactService` (`app/context/artifacts/shared_user_scope.py`) umhüllt deshalb
den ADK-Service und legt **nur** die `user:`-Artifacts aller Agents unter den gemeinsamen
App-Namen `user_documents`. Session-Artifacts bleiben pro Agent; verschiedene User bleiben
getrennt.

`ToolContext.list_artifacts()` liefert Session- **und** `user:`-Artifacts, obwohl der
Docstring nur „attached to the current session“ sagt (`agents/context.py:616`).

## 5. Tools (`app/context/artifacts/document_tools.py`)

| Tool | Zweck | Rückgabe |
|---|---|---|
| `save_document(content, filename, format, scope="session")` | Markdown oder PDF speichern; nur auf ausdrücklichen Wunsch | `{"status": "ok", "filename", "version", "mime_type", "size_bytes"}` |
| `list_documents()` | Session- und User-Dokumente, neueste zuerst | `documents[]` mit `filename`, `scope`, `latest_version`, `mime_type`, `saved_at`, `source`; dazu `now` |
| `load_document(filename, version=None)` | Text laden; PDF-Text per pypdf | `text` (max. 20'000 Zeichen), `truncated`, `total_chars`, `version`, `saved_at` |

Fehler kommen immer als `{"status": "error", "message": …}`.

- **Dateinamen:** nur `[A-Za-z0-9._-]`, Endung gemäss `format` erzwungen, `user:` nur über
  `scope` (`app/context/artifacts/filenames.py`).
- **PDF:** Markdown → HTML (`markdown`) → PDF (`fpdf2` `write_html`), A4, DejaVu Sans/Mono
  eingebettet (`app/assets/fonts/`, Lizenz `DejaVu-LICENSE.txt`) für Umlaute und Sonderzeichen.
  Überschriften, Absätze, Listen, fett/kursiv, Code, Zitate, Tabellen. Rohes HTML und Bilder
  werden **nicht** gerendert (fpdf2 `<img>` würde lokale Dateien oder URLs laden).
  Verschachtelte Listen brauchen 4 Leerzeichen Einzug (Python-Markdown).
- **Kürzung beim Laden:** 20'000 Zeichen gegen Context Rot; der Agent sagt dem User, wenn
  gekürzt wurde.

### Eigene Tools statt `load_artifacts`

Das eingebaute `load_artifacts` (`tools/load_artifacts_tool.py`) listet vor **jeder**
LLM-Anfrage alle Artifacts (mit GCS zwei `list_blobs` pro Anfrage) und schreibt sie in die
Instruction; geladene Artifacts hängt es ungekürzt an die nächste Anfrage, PDFs als
`inline_data` an Gemini; es gibt keinen Versionsparameter. Für unsere Text-Zusammenfassungen
sind Kürzung, Versionen, Metadaten (`saved_at`, `source`) und keine GCS-Aufrufe ohne Bedarf
wichtiger als natives PDF-Verständnis. `load_artifacts` lohnt sich für gescannte PDFs oder
Bilder (dann mit `process_artifact_names` einschränken).

## 6. Einbau in die Agents

**Summarizer** (`summaryzer_agent`): `save_document`, `list_documents`, `load_document` und der
Prompt-Abschnitt `# Dokumente speichern und laden` (Priorität 1 der Tool-Discovery; die
Tool-Beschreibungen sind Priorität 2). Beispiel: „Lade meine Zusammenfassung von gestern und
kürze sie weiter.“

**Summarizer + Critique** (`summary_review_agent`, ADK-`Workflow`): Speichern entscheidet Code,
kein LLM; der `review_summarizer` hat keine Tools.

```
START → prepare ─ summarize → review_summarizer → record → critique_agent → judge → finalize
                └ save ─────→ save_summary
```

- Upload mit getipptem Text wie „… als PDF für später speichern“: `finalize` speichert nach der
  Critique die beste Version mit der Bewertung als **Anhang** (`saving.py`) als
  `zusammenfassung-<upload>.pdf`.
- Kurze Folgenachricht wie „Speichere das als Markdown“: `save_summary` speichert die vorherige
  Zusammenfassung ohne neue Runde (keine LLM-Kosten).
- Erkannt werden Verbformen (speichern, save, export, download, enregistrer, 保存 …); `pdf` →
  PDF, sonst Markdown; „für später“, „dauerhaft“, „keep“ … → User-Scope. Text **im** Dokument
  zählt nie als Speicherwunsch. Bei eingefügtem Text ohne Datei ist der Text das Original;
  Speichern dort per Folgenachricht.
- Der externe **Critique-Agent** (A2A) hat keinen Bucket-Zugriff; er bekommt nur Original und
  Zusammenfassung als Text.

## 7. Tests

```powershell
# Ohne GCP und ohne LLM (InMemoryArtifactService)
& .\.venv\Scripts\python.exe -m pytest tests/test_artifact_service.py tests/test_document_tools.py tests/test_summary_review_saving.py -v --no-cov

# End-to-End gegen die laufende App (echte LLM-Aufrufe, GCS, Critique-Agent erreichbar)
$env:RUN_ARTIFACT_E2E="1"; & .\.venv\Scripts\python.exe -m pytest tests/test_artifact_e2e.py -v -s --no-cov
gcloud storage ls -r gs://<bucket>/
```

Abgedeckt: Factory, Dateinamen, Upload → Artifact → Download, Markdown/PDF speichern und laden,
Versionen 0 und 1, `user:` über Sessions und über Agents, Kürzung, Fehlerfälle, Tool-Schemas,
Speichern im Workflow (Anhang, Folgebefehl, kein Speichern ohne Wunsch, Wunsch im Dokument
ignoriert).

## 8. Kosten

- Speicher: Standard in europe-west3, Dokumente meist 1–50 KB; durch den 30-Tage-Lifecycle
  bleibt der Bestand klein. Kein Soft Delete.
- Operationen: pro Speichern 1 List + 1 Upload, pro `list_documents` 2 Lists + 1 Lesezugriff pro
  Dokument, pro `load_document` 2 Lists + 2 Lesezugriffe. Keine GCS-Aufrufe in LLM-Anfragen
  ohne Tool-Aufruf.
- LLM: `load_document` begrenzt den geladenen Text auf 20'000 Zeichen; der Folgebefehl
  „Speichere das“ im Workflow braucht keinen LLM-Aufruf.
- Lokal ohne GCP: `ARTIFACT_SERVICE=memory`.

## 9. Workarounds wegen ADK-Verhalten (2.15.0)

| # | Verhalten im Code | Workaround |
|---|---|---|
| 1 | `user:`-Artifacts sind pro `app_name` getrennt (`artifacts/gcs_artifact_service.py:235`); ein Agent pro App sieht die Dokumente anderer Agents nicht. | `SharedUserScopeArtifactService` legt `user:`-Artifacts unter `user_documents`. |
| 2 | `FunctionNode._to_event()` übernimmt aus `ctx.actions` nur `state_delta`, nicht `artifact_delta` (`workflow/_function_node.py:602`). | `answer_event()` im Workflow kopiert `artifact_delta` ins zurückgegebene Event. |
| 3 | `FunctionTool` erzeugt aus dem `Args:`-Abschnitt des Docstrings **keine** Parameterbeschreibungen; der ganze Docstring wird die Tool-Beschreibung. | Parameter mit `Annotated[..., Field(description=...)]` beschreiben. |
| 4 | Das Schema für `int \| None` hängt von der API-Variante ab: Gemini API `anyOf [integer, null]`, Vertex `integer` + `nullable` (`tools/function_tool.py:246`). | Test akzeptiert beide Formen. |
| 5 | Der Docstring von `Context.list_artifacts()` nennt nur Session-Artifacts, der Code liefert auch `user:` (`agents/context.py:616`). | Kein Code nötig; in `list_documents` als `scope` ausgewiesen. |
| 6 | ADK-Services sind Pydantic-Modelle; Methoden lassen sich in Tests nicht auf der Instanz ersetzen. | In Tests die Klasse patchen. |
| 7 | Die Doku der Lecture nennt ADK 2.14.1, installiert ist 2.15.0. | Alles gegen 2.15.0 geprüft. |

Kein Workaround nötig für: Versionierung (`if_generation_match=0` mit Retry), MIME-Types beim
Laden (`content_type` des Objekts), `ToolContext` = `CallbackContext` = `Context`.
