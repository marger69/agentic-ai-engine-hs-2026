# Logging, Metriken, Tracing und Audit Logs in GCP

**Untersuchter Stand:** Projekt `agentic-ai-engineering-515514`, Cloud-Run-Service
`agentic-ai-engineering` in `europe-west3`, Revisionen `00001` bis `00005`. Abgefragt am
2026-12-11 über `gcloud` und die REST-APIs von Cloud Logging, Monitoring, Trace und Error
Reporting. Alle Abfragen waren nur lesend; an der Konfiguration wurde nichts geändert.

**Zeitraum:** Die Abfragen decken 7 Tage ab (Traces: 24 Stunden). Der Service besteht erst seit
dem 2026-12-11 um 10:32 UTC (erste Revision). Die Zahlen beschreiben also im Wesentlichen diesen
einen Tag. Eine Vermutung ist als **(Vermutung)** markiert, alles andere ist in den Abfragen belegt.

Wie die App Traces erzeugt, steht in [app/telemetry.py](../app/telemetry.py); die
Log-Konfiguration in [app/config.py](../app/config.py) (`configure_logging`). Die Regionen der
Dienste stehen in [deploy/README.md](../deploy/README.md#11-architecture).

---

## 1. Kurzfassung

| Bereich | GCP-Dienst | Was die App beiträgt | Ist-Zustand im Projekt |
|---|---|---|---|
| Logging | Cloud Logging | structlog schreibt JSON-Zeilen mit `severity` und Trace-ID nach stdout/stderr | Eingeschaltet. App-Logs im Bucket `eu-default` (`europe-west3`, 30 Tage) |
| Metriken | Cloud Monitoring | nichts Eigenes; Cloud Run liefert die Metriken automatisch | Metriken vorhanden. **Keine** Alerts, Uptime-Checks, Dashboards, log-basierten Metriken oder Benachrichtigungskanäle |
| Tracing | Cloud Trace | OpenTelemetry mit ADK-Exporter (`get_gcp_exporters`), Sampling 100 % | Eingeschaltet. 153 Traces in 24 h, mit ADK-Spans (`invoke_agent`, `generate_content`, `execute_tool`) |
| Audit Logs | Cloud Audit Logs | nichts; Google schreibt sie selbst | Nur die Pflicht-Logs (Admin Activity, System Event). **Data Access Logs sind aus** |
| Fehler | Error Reporting | — | **API nicht aktiviert.** Tracebacks sind nur in Cloud Logging zu finden |

Logs und Traces sind verknüpft: Ein App-Log-Eintrag trägt die Trace-ID, und Cloud Logging zeigt
dazu den Link „View trace“. Was fehlt, ist alles, was aktiv meldet: Kein Alert benachrichtigt bei
Fehlern, Ausfällen oder Kosten (ausser dem Budget-Alarm der Abrechnung, siehe
[README, 2.2](../README.md#22-set-a-gcp-billing-limit)).

---

## 2. Cloud Logging

### 2.1 Weg eines Log-Eintrags

```
App (structlog, JSON)  ─┐
uvicorn, ADK, google-genai (stdlib logging, Klartext) ─┤→ stdout / stderr des Containers
                                                       ↓
                       Cloud Run schreibt run.googleapis.com/stdout | stderr
                       und pro HTTP-Anfrage run.googleapis.com/requests
                                                       ↓
       Log Router:  Sink _Default  → Bucket eu-default   (europe-west3, 30 Tage)
                    Sink _Required → Bucket _Required    (global, 400 Tage, nur Audit Logs)
```

| Bucket | Region | Aufbewahrung | Inhalt |
|---|---|---|---|
| `eu-default` | `europe-west3` | 30 Tage | alles ausser den Pflicht-Audit-Logs (Ziel des Sinks `_Default`) |
| `_Required` | global | 400 Tage | Admin Activity, System Event, Access Transparency |
| `_Default` | global | 30 Tage | nicht mehr Ziel des Sinks `_Default` (der zeigt auf `eu-default`) |

Es gibt keine eigenen Sinks (etwa nach BigQuery) und keine Ausschlüsse.

### 2.2 Welche Logs der Service schreibt

Einträge des Service in 7 Tagen, nach Log-Name:

| Log | Einträge | Inhalt |
|---|---|---|
| `run.googleapis.com/stderr` | 1092 | App-Logs (structlog), Tracebacks, Bibliotheks-Logs |
| `run.googleapis.com/stdout` | 628 | vor allem uvicorn-Zugriffslogs |
| `run.googleapis.com/requests` | 264 | ein Eintrag pro HTTP-Anfrage (Methode, Status, Latenz, URL, Trace) |
| `run.googleapis.com/varlog/system` | 12 | Start und Stopp von Instanzen |
| `cloudaudit.googleapis.com/system_event` | 3 | Systemereignisse des Service |
| `cloudaudit.googleapis.com/activity` | 1 | Konfigurationsänderung am Service |

Ein strukturierter App-Eintrag sieht so aus (gekürzt):

```json
{
  "logName": "projects/agentic-ai-engineering-515514/logs/run.googleapis.com%2Fstderr",
  "severity": "INFO",
  "jsonPayload": {
    "event": "workflow.human_decision", "logger": "weather_risk",
    "action": "APPROVE", "status": "APPROVED", "has_comment": false,
    "workflow_id": "565781ec-…"
  },
  "trace": "projects/agentic-ai-engineering-515514/traces/921db3e0…"
}
```

`severity` setzt `_rename_level_to_severity`, das Feld `trace` kommt aus
`logging.googleapis.com/trace`, das `_inject_otel_trace_context` aus dem aktiven OTel-Span
schreibt (beides in `app/config.py`).

### 2.3 Severity-Verteilung

stdout und stderr, 2000 neueste Einträge in 7 Tagen:

| Severity | Einträge |
|---|---|
| (keine, `DEFAULT`) | 1416 |
| `INFO` | 576 |
| `WARNING` | 5 |
| `ERROR` | 3 |

Die Einträge ohne Severity sind Klartext aus dem stdlib-`logging`: uvicorn-Zugriffslogs
(`GET /health … 200 OK` allein 206 von 400 Stichproben), Meldungen von google-genai
(`Sending out request, model: …`) und ADK (`Runner closed.`, `Plugin … registered.`).
`logging.basicConfig(format="%(message)s")` gibt sie als reinen Text aus, deshalb erkennt Cloud
Logging ihre Stufe nicht.

Die Fehler und Warnungen dieses Tages:

| Zeit (UTC) | Revision | Eintrag |
|---|---|---|
| 10:32 | `00001` | `Failed to create agent runner` / `Failed to initialise agent on connect`: `403 PERMISSION_DENIED … aiplatform.sessions.create`. Dem Laufzeitkonto fehlte das Recht; ab den späteren Revisionen tritt der Fehler nicht mehr auf. Das passende Recht steckt in `roles/aiplatform.agentContextEditor` (siehe [deploy/README.md, 1.3](../deploy/README.md#13-one-time-setup)) |
| 12:31–13:35 | `00004`/`00005` | 5 × WARNING `Critique agent unavailable; summary not evaluated`: der HuggingFace-Space war pausiert |
| 13:17 | `00004` | 3 Tracebacks aus `google/adk/workflow/_node_runner.py`, die einen Fehler eines Workflow-Knotens weiterreichen |

### 2.4 Nützliche Abfragen

```bash
# Warnungen und Fehler der letzten 15 Minuten
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="agentic-ai-engineering" AND severity>=WARNING' \
  --project agentic-ai-engineering-515514 --freshness 15m --limit 30

# Alle Einträge eines Requests (Trace-ID aus dem Request-Log)
gcloud logging read 'trace="projects/agentic-ai-engineering-515514/traces/<TRACE_ID>"' \
  --project agentic-ai-engineering-515514

# Ein bestimmtes App-Ereignis
gcloud logging read 'jsonPayload.event="workflow.human_decision"' --project agentic-ai-engineering-515514 --freshness 1d
```

In der Console: **Logging → Logs Explorer**, Ressource *Cloud Run Revision*.

---

## 3. Cloud Monitoring (Metriken)

### 3.1 Vorhandene Metriken

Cloud Run schreibt seine Metriken ohne Zutun der App. Werte über 7 Tage, abgefragt über
`monitoring.googleapis.com/v3/…/timeSeries`:

| Metrik | Wert | Lesart |
|---|---|---|
| `run.googleapis.com/request_count`, 1xx | 60 | `101 Switching Protocols`: WebSocket-Verbindungen des Chats |
| ebenso, 2xx | 156 | normale Antworten |
| ebenso, 3xx | 166 | `304 Not Modified` für JS- und CSS-Dateien aus dem Browser-Cache |
| ebenso, 4xx | 14 | 7 × `404` auf `/api/v1/rag/files` (RAG ist aus), 7 × `403` vor der öffentlichen Freigabe |
| ebenso, 5xx | 0 | |
| `run.googleapis.com/request_latencies`, p95 | ≈ 323 s | verzerrt, siehe unten |
| `run.googleapis.com/container/instance_count`, Maximum | 2 | Grenze ist `maxScale: 3` |
| `run.googleapis.com/container/billable_instance_time`, Summe | ≈ 11 134 s (3,1 h) | abgerechnete Instanzzeit |

**Die Latenz ist für diesen Service kaum aussagekräftig.** Cloud Run misst eine Anfrage bis zum
Ende der Verbindung. Ein WebSocket-Chat oder ein SSE-Strom des Weather-Risk-Teams bleibt
minutenlang offen und zählt als eine minutenlange „Anfrage“. Die p95 von rund 5 Minuten zeigt also
die Dauer von Chat-Sitzungen, nicht die Antwortzeit des Agenten. Wie lange ein Agent wirklich
braucht, zeigen die Spans in Cloud Trace (Abschnitt 4).

Weitere Metriken stehen bereit, ohne dass hier Werte abgefragt wurden: CPU- und
Speicherauslastung (`container/cpu/utilizations`, `container/memory/utilizations`), Start-Latenz
(`container/startup_latencies`) und die Vertex-AI-Metriken der Gemini-Aufrufe.

### 3.2 Was nicht eingerichtet ist

| Baustein | Stand | Folge |
|---|---|---|
| Alert-Policies | keine | Niemand wird bei 5xx, Fehlern im Log oder hoher Instanzzahl benachrichtigt |
| Benachrichtigungskanäle | keine | ein Alert hätte kein Ziel |
| Uptime-Checks | keine | ein Ausfall der öffentlichen URL fällt nicht auf |
| Dashboards | keine eigenen | nur die Standardansicht des Service (*Cloud Run → Service → Metrics*) |
| Log-basierte Metriken | keine | App-Ereignisse wie `Critique agent unavailable` lassen sich nicht zählen oder alarmieren |

Der Budget-Alarm aus [README, 2.2](../README.md#22-set-a-gcp-billing-limit) ist eine Funktion der
Abrechnung, nicht von Cloud Monitoring. Er meldet Kosten, keine Fehler.

---

## 4. Cloud Trace

**Setup:** [app/telemetry.py](../app/telemetry.py) installiert auf Cloud Run (`K_SERVICE` gesetzt)
einen OpenTelemetry-`TracerProvider` mit den Exportern aus ADKs `get_gcp_exporters`. Die Spans
gehen über OTLP an `telemetry.googleapis.com`. FastAPI, httpx und requests sind instrumentiert.
ADK selbst erzeugt die Agent-Spans nach den GenAI-Konventionen. `deploy/service.yaml` setzt
`OTEL_ENABLED=true` und `OTEL_TRACES_SAMPLER_RATIO=1.0`; das Laufzeitkonto hat
`roles/cloudtrace.agent`.

**Ist-Zustand (24 h, Cloud Trace API v1):**

- 153 Traces. Ihre Root-Spans: 124 × `GET /health` (81 %), 9 × `/api/v1/ws/chat`, 7 × `/`,
  der Rest REST-Endpunkte.
- 14 Traces enthalten Agent-Spans. Häufigste Spans darin: `HTTP` 199, `GET` 57,
  `generate_content` 55, `POST` 55, `invoke_workflow` 44, `invoke_agent` 44, `invoke_node` 19,
  `execute_tool` 12.

Ein Chat-Turn ist damit als Baum sichtbar: WebSocket → `invoke_workflow`/`invoke_agent` →
`generate_content` (Gemini) und `execute_tool` (Tools, MCP, A2A) → HTTP-Aufrufe nach aussen. Die
Log-Einträge desselben Turns sind über die Trace-ID verbunden.

**Speicherort:** Die Trace-Daten liegen in `us`, nicht in der EU (siehe
[deploy/README.md, 1.1](../deploy/README.md#11-architecture)).

**Hinweis zur Abfrage:** Über das Standard-Kontingent von gcloud scheitert die Trace-API mit
`Quota exceeded for quota metric 'Read requests (free)'`. Mit dem Header
`x-goog-user-project: agentic-ai-engineering-515514` wird die Abfrage dem eigenen Projekt
angerechnet und läuft.

In der Console: **Trace → Trace explorer**.

---

## 5. Cloud Audit Logs

### 5.1 Arten und Stand im Projekt

| Art | Was sie festhält | Stand | Aufbewahrung |
|---|---|---|---|
| Admin Activity | Änderungen an Konfiguration und Rechten (anlegen, löschen, IAM) | immer an, nicht abschaltbar | 400 Tage, Bucket `_Required` |
| System Event | Aktionen von Google selbst (z. B. Instanzen einer Revision) | immer an | 400 Tage, `_Required` |
| Data Access | Lesen von Konfiguration und Daten (z. B. Objekte im Bucket, Memory-Bank-Abfragen) | **aus**: Die IAM-Richtlinie des Projekts hat keine `auditConfigs` | — |
| Policy Denied | von einer Sicherheitsrichtlinie abgelehnte Zugriffe | in 7 Tagen kein Eintrag | — |

In 7 Tagen: 133 Admin-Activity- und 19 System-Event-Einträge.

### 5.2 Was die Admin-Activity-Logs zeigen

Häufigste Aktionen (Dienst und Methode):

| Anzahl | Dienst | Methode |
|---|---|---|
| 28 | Resource Manager | `SetIamPolicy` (IAM-Rollen im Projekt) |
| 9 | IAM | `iam.serviceAccounts.actAs` |
| 8 | Cloud Storage | `storage.setIamPermissions` |
| 8 | Cloud Build | `CreateBuild` |
| 8 | Vertex AI | `VertexRagDataService.CreateRagCorpus` |
| 7 / 5 | Cloud Storage | `storage.buckets.update` / `storage.buckets.create` |
| 6 / 6 / 4 | Service Usage | `DisableService` / `BatchEnableServices` / `EnableService` |
| 5 / 4 | Vertex AI | `MemoryBankService.CreateMemory` / `GenerateMemories` |
| 4 | Cloud Run | `Services.ReplaceService` (Deploys) |
| 3 | Artifact Registry | `CreateRepository` |

Ein Beispiel für den Nutzen: Die öffentliche Freigabe des Service (`allUsers` →
`roles/run.invoker`) steht als `google.cloud.run.v1.Services.SetIamPolicy` vom
2026-12-11 um 11:42:48 UTC im Log, mit dem Konto, das sie ausgeführt hat.

```bash
gcloud logging read 'logName:"cloudaudit.googleapis.com%2Factivity" AND protoPayload.serviceName="run.googleapis.com"' \
  --project agentic-ai-engineering-515514 --freshness 7d \
  --format="value(timestamp,protoPayload.methodName,protoPayload.authenticationInfo.principalEmail)"
```

In der Console: **Logging → Logs Explorer**, Log-Name *cloudaudit.googleapis.com/activity*, oder
**IAM & Admin → Audit Logs** für die Data-Access-Einstellungen.

---

## 6. Error Reporting

Die Error Reporting API ist im Projekt **nicht aktiviert** (`Error Reporting API has not been used
in project … or it is disabled`). Die drei Tracebacks vom 2026-12-11 um 13:17 UTC werden deshalb
nicht gruppiert und nicht gemeldet; sie sind nur über eine Suche in Cloud Logging zu finden.

---

## 7. Befunde

1. **Gut zwei Drittel der Log-Einträge haben keine Severity** (1416 von 2000). uvicorn, ADK und google-genai loggen
   über das stdlib-`logging` als Klartext. Ein Filter `severity>=WARNING` übersieht deshalb
   Warnungen dieser Bibliotheken. Nur die App-eigenen structlog-Einträge sind strukturiert.
2. **Health-Checks dominieren Logs und Traces.** 81 % der Traces und rund die Hälfte der
   Klartext-Logs sind `GET /health`. Bei `OTEL_TRACES_SAMPLER_RATIO=1.0` kostet das
   Trace-Speicher und erschwert die Suche nach Agent-Traces.
3. **Die Latenzmetrik misst Verbindungsdauer.** Wegen WebSocket und SSE taugt
   `request_latencies` nicht als Antwortzeit. Die Agentenlaufzeit steht nur in Cloud Trace.
4. **Nichts meldet aktiv.** Es gibt keine Alerts, Kanäle, Uptime-Checks oder log-basierten
   Metriken. Der `403 PERMISSION_DENIED` der ersten Revision und die fünf
   `Critique agent unavailable` fielen nur auf, weil jemand die Logs gelesen hat.
5. **Data Access Logs sind aus.** Konfigurationsänderungen sind lückenlos nachvollziehbar, wer
   welche Artefakte oder Erinnerungen gelesen hat aber nicht. Für eine öffentliche App ohne
   Login wäre das nur eingeschränkt aussagekräftig, weil alle Nutzer dieselbe `USER_ID` teilen
   (siehe [backend_architecture.md, Befund 4](backend_architecture.md#4-befunde)).
6. **Error Reporting ist aus.** Tracebacks werden weder gruppiert noch gezählt.
7. **Regionen uneinheitlich.** Logs liegen in `europe-west3`, Audit Logs `global`, Traces in `us`.
