# ADK Runner – Analyse des Quellcodes

**Untersuchte Version:** `google-adk` **2.15.0** (PyPI-Wheel, installiert in `.venv` dieses Projekts).
Das Wheel enthält keinen Commit-Hash (`direct_url.json` fehlt). Die Referenzen gelten für den Release-Stand 2.15.0.
**Abgleich mit 2.14.1** (Prüfungsversion): Abschnitt [6](#6-abgleich-mit-google-adk-2141). Die Kernaussagen
gelten dort unverändert; die Unterschiede und die Zeilenangaben für 2.14.1 stehen in Abschnitt 6.

**Zeilenangaben** beziehen sich auf `.venv/Lib/site-packages/google/adk/`. `runners.py:1130` bedeutet also
`google/adk/runners.py`, Zeile 1130. Eine Vermutung ist als **(Vermutung)** markiert, alles andere ist
im Code oder im Demo-Lauf belegt.

**Demo:** [runner_demo.py](runner_demo.py). Sie lief am 2026-12-10 gegen Vertex AI (`gemini-3.5-flash`, ADC aus `.env`).
Die Ausgabe steht in Abschnitt 3.3.

---

## 1. Kurzfassung

Der `Runner` verbindet einen Agenten (oder einen Workflow-Knoten) mit den Diensten, die ein Gespräch
dauerhaft machen: `SessionService`, `ArtifactService`, `MemoryService` und `CredentialService`.
Pro Nutzernachricht lädt er die Session, erzeugt einen `InvocationContext` mit eigener `invocation_id`,
speichert die Nutzernachricht als Event und startet den Root-Agenten. Der Agent schreibt seine Events in
eine Queue. Der Runner nimmt sie dort heraus, gibt sie durch die Plugin-Hooks, speichert jedes nicht-partielle
Event mit `session_service.append_event` und gibt es dann an den Aufrufer weiter. State ändert sich
nie direkt: Tools und Callbacks schreiben in ein `state_delta` am Event, und erst `append_event`
überträgt es in die Session. Um diesen Ablauf legt der Runner Plugins (Lifecycle-Hooks), OpenTelemetry-Spans,
Abbruch- und Fehlerbehandlung sowie Compaction. Persistenz, Auth, Mandantentrennung, Skalierung und Monitoring
liefert er nicht. Sie kommen über die injizierten Services oder aus der umgebenden Anwendung.

---

## 2. Sequenzdiagramm `run_async` (Root = `LlmAgent`, 2.15.0)

In 2.15.0 läuft ein Root-`LlmAgent` **nicht** mehr über den alten Pfad `_run_with_trace`/`_exec_with_plugin`,
sondern über die Node-Runtime `workflow/_node_runner_utils.run_node_async` (`runners.py:1189-1236`).

```mermaid
sequenceDiagram
    autonumber
    participant C as Aufrufer
    participant R as Runner.run_async
    participant N as _node_runner_utils.run_node_async
    participant SS as SessionService
    participant PM as PluginManager
    participant Q as ic._event_queue
    participant A as Root-Agent (Task)
    participant LLM as Modell / Tools

    C->>R: run_async(user_id, session_id, new_message, state_delta)
    R->>R: role='user' erzwingen (1183)
    R->>SS: get_session() [_get_or_create_session, 967]
    R->>R: Agent wählen: _find_agent_to_run (1206-1211)
    R->>N: _run_node_async(node=agent_to_run, session)
    N->>N: invocation_id aus FunctionResponse / Task-Scope auflösen (84-103)
    N->>N: InvocationContext erzeugen [_new_invocation_context, runners 2090]
    N->>Q: ic._event_queue = asyncio.Queue() (121)
    Note over N: _run_invocation_lifecycle (149) umschließt alles Folgende
    N->>PM: on_user_message_callback (163)
    N->>SS: append_event(User-Event + state_delta) (190 → runners 708)
    N->>PM: before_run_callback (219)
    alt before_run liefert Content
        N->>SS: append_event(Early-Exit-Event)
        N-->>C: Event
    else normal
        N->>A: create_task(_drive_root_node) (288)
        loop Agent-Schritte
            A->>PM: before_agent / before_model
            A->>LLM: generate_content
            A->>Q: _enqueue_event(Event) – wartet auf 'processed' (invocation_context 514)
            N->>PM: on_event_callback (runners 821)
            N->>SS: append_event (nur nicht-partiell) (runners 833)
            N-->>C: yield Event (runners 836)
            N->>A: processed.set() (runners 839)
            opt Function Call
                A->>PM: before_tool
                A->>LLM: Tool ausführen (schreibt tool_context.state → actions.state_delta)
                A->>Q: Function-Response-Event (mit state_delta)
            end
        end
        A->>Q: done_sentinel (286)
        N->>N: _cleanup_root_task (300) – wirft Agent-Exception erneut
    end
    Note over N: Lifecycle-Exit: after_run_callback + Compaction<br/>oder on_run_error / Abort-Versiegelung
    N-->>C: Generator endet
```

---

## 3. Antworten auf die Leitfragen

### 3.1 Aufbau: Klassen, Konstruktor, Runner ↔ Agent ↔ App

**Klassen in `runners.py`**
- `Runner` (`runners.py:204`): die eigentliche Implementierung.
- `InMemoryRunner(Runner)` (`runners.py:2336`): Komfortklasse für Tests. Sie setzt `InMemoryArtifactService`,
  `InMemorySessionService` und `InMemoryMemoryService` fest ein (`2370-2386`), und `app_name` ist standardmäßig
  `'InMemoryRunner'` (`2374-2375`).

**Konstruktor** (`runners.py:251-319`, nur Keyword-Argumente):

| Parameter | Pflicht? | Bedeutung |
|---|---|---|
| `session_service` | **ja** (kein Default) | Einziger Service ohne Default |
| genau **eins** von `app` / `agent` / `node` | **ja** | sonst `ValueError` (`_resolve_app`, `349-367`) |
| `app_name` | Pflicht, wenn `agent` übergeben wird (`390-393`) | mit `app` nur Override, mit `node` Default `node.name` |
| `artifact_service`, `memory_service`, `credential_service` | nein (`None`) | ohne Service sind die Funktionen nicht verfügbar |
| `plugins` | nein, **deprecated** (`369-380`) | Plugins gehören in die `App` |
| `plugin_close_timeout` | nein (5.0 s) | Timeout für `plugin.close()` |
| `auto_create_session` | nein (`False`) | fehlende Session: anlegen oder `SessionNotFoundError` (`967-1007`) |

**Zusammenhang Runner – Agent – App**
- Intern arbeitet der Runner immer mit einer `App`. Ein bloßer `agent` oder `node` wird mit
  `App.model_construct(...)` eingepackt, ohne Validierung (`394-403`, Kommentar `385-388`: Kompatibilität mit v1).
- Die `App` (`apps/app.py:53-89`) trägt `name`, `root_agent` (ein `BaseNode`), `plugins`,
  `events_compaction_config`, `context_cache_config` und `resumability_config`. Der Runner übernimmt diese Werte in
  `__init__` (`298-311`).
- `root_agent` darf ein `BaseAgent` sein, aber auch ein beliebiger `BaseNode`, z. B. ein `Workflow`. Das Projekt
  nutzt beides: `InMemoryRunner(node=workflow, ...)` in `app/weather_risk/adk_team_workflow.py:127`.
- Der Runner selbst hat keinen Zustand pro Gespräch. Session, State und Events liegen im `SessionService`.
  Eine Runner-Instanz kann deshalb viele Sessions bedienen; der API-Server hält einen Runner pro App
  (`cli/api_server.py:1228-1306`).
- Nebenbei: Der Runner warnt, wenn das Verzeichnis des Agenten nicht zu `app_name` passt (`460-480`),
  und wenn Agent-Transfer ohne `context_cache_config` läuft (`482-498`).

### 3.2 Einstiegspunkte

| Methode | Zeilen | Zweck |
|---|---|---|
| `run_async(...)` | `1130-1393` | **Haupteinstieg.** Async-Generator mit `Event`s. Zusätzliche Parameter: `invocation_id` (Resume), `yield_user_message`, `abort_signal` |
| `run(...)` | `1009-1128` | **Synchroner** Wrapper; laut Docstring „only for local testing and convenience“ (`1020-1022`) |
| `run_live(...)` | `1692-1768` | **Experimentell** (`1747-1749`). Bidirektionales Streaming über eine `LiveRequestQueue` (Audio/Video), delegiert an `live/_runner_utils.run_live` (`live/_runner_utils.py:183`) |
| `run_debug(...)` | `1811-1918` | Hilfe für Experimente: legt die Session an, nimmt Strings an und gibt die Events aus |
| `rewind_async(...)` | `1395-1433` | Setzt die Session auf den Stand vor einer Invocation zurück und dreht State- und Artifact-Deltas zurück |
| `close()` / `async with` | `2285-2333` | Schließt Toolsets (z. B. MCP), Plugins und `session_service.flush()` |

**Wie `run` synchron funktioniert** (`1047-1128`):
1. Ein **eigener Thread** (`create_thread`, `1089`) startet mit `asyncio.run()` eine neue Event-Loop und iteriert
   darin `run_async` (`1057-1075`).
2. Die Events gehen über eine thread-sichere `queue.Queue` zurück und werden synchron weitergegeben (`1094-1106`).
3. Mit `contextvars.copy_context()` landet die Invocation im OpenTelemetry-Trace des Aufrufers (`1086-1089`).
4. Bricht der Aufrufer die Iteration ab, wird der Task in der fremden Loop mit
   `call_soon_threadsafe(task.cancel, _CALLER_CLOSED_EARLY_MSG)` abgebrochen (`1107-1119`). `after_run` läuft trotzdem.
5. Exceptions aus dem Thread werden im aufrufenden Thread erneut geworfen. `CancelledError` und `SystemExit` werden in
   `RuntimeError` verpackt, damit sie die Loop bzw. den Prozess des Aufrufers nicht beenden (`1121-1128`).

Folge: Jeder `run()`-Aufruf erzeugt einen Thread und eine Event-Loop. Async-Ressourcen, die an eine andere Loop
gebunden sind (Clients, Locks), können darin nicht verwendet werden. **(Vermutung, aus dem Aufbau abgeleitet)**

### 3.3 Ablauf eines Aufrufs Schritt für Schritt

**Verzweigung in `run_async`** (`1177-1393`):
1. `new_message` bekommt immer `role='user'`. Das Objekt des Aufrufers bleibt unverändert (`1183-1184`).
2. **Root ist `LlmAgent`** (Modus `chat` oder `task`): Session laden (`1200-1204`), Agent wählen (`1206-1211`),
   dann `_run_node_async` (`1220-1236` → `546` → `workflow/_node_runner_utils.py:49`).
3. **Root ist ein anderer `BaseNode`** (z. B. `Workflow`): ebenfalls `_run_node_async` (`1240-1257`).
4. **Sonst** (alter `BaseAgent`-Pfad, z. B. eigene `BaseAgent`-Subklassen): `_run_with_trace` → `_exec_with_plugin`
   (`1259-1393`, `1564-1629`).

**Node-Pfad im Detail** (`workflow/_node_runner_utils.py`):

| Schritt | Code | Was passiert |
|---|---|---|
| Session laden | `69-74` → `runners.py:967` | `session_service.get_session(...)`. Beim In-Memory-Service ist das eine **Kopie** (`sessions/in_memory_session_service.py:240-243`) |
| Resume erkennen | `77-103` | FunctionResponses in `new_message` werden ihren FunctionCalls zugeordnet, daraus ergibt sich die `invocation_id` (`runners.py:632-679`). Sonst wird ein offener Task-Scope fortgesetzt (`runners.py:87`) |
| Invocation Context | `105-122` → `runners.py:2090-2155` | `InvocationContext` mit allen Services, `PluginManager`, `run_config`, neuer `invocation_id` (`new_invocation_context_id`) und `asyncio.Queue` als Event-Kanal |
| Lifecycle öffnen | `149-159` → `utils/_runner_utils.py:193` | Kontextmanager für Fehler-, Abbruch-, `after_run`- und Compaction-Logik |
| Nutzernachricht | `160-206` | `on_user_message_callback` (Plugins dürfen die Nachricht ersetzen), dann `_append_user_event` → `append_event` mit `state_delta` des Aufrufers (`runners.py:681-710`). Dieses Event läuft **nicht** durch `on_event_callback` |
| `before_run` | `219-232` | Gibt ein Plugin `Content` zurück, wird nur dieses Event erzeugt und gespeichert: Kurzschluss, z. B. für Guardrails |
| Agent starten | `235-288` | `Context(ic)`, Root-Knoten als **eigener `asyncio.Task`**. Hat der Root Sub-Agents oder ist er kein Agent, kommt ein `DynamicNodeScheduler` dazu (`241-245`) |
| Events konsumieren | `291-296` → `runners.py:769-847` | Schleife über die Queue: `on_event_callback` → `append_event` (nur nicht-partiell) → `yield` → `processed.set()` |
| Aufräumen | `297-308` → `runners.py:849-885` | Den Task abbrechen, falls der Aufrufer früher aufgehört hat. Eine Exception aus dem Agenten wird **erneut geworfen**. Bei Abbruch werden Abort-Events erzeugt |

**Welcher Agent antwortet?** `_find_agent_to_run` (`runners.py:1779-1809` → `agents/_agent_router.py:146`).
Laut Docstring (`1784-1791`) ist das in dieser Reihenfolge:
- der Agent, dessen FunctionCall gerade mit einer FunctionResponse beantwortet wird,
- sonst der Agent, der zuletzt geantwortet hat, falls er an andere Agenten übergeben darf,
- sonst der Root-Agent.

Damit bleibt ein Gespräch nach `transfer_to_agent` beim Sub-Agenten. Im Node-Pfad gilt diese Auswahl nur im
`chat`-Modus (`_uses_legacy_sub_agent_picker`, `1770-1777`).

**Backpressure:** `InvocationContext._enqueue_event` (`agents/invocation_context.py:514-535`) **blockiert** den Agenten bei
jedem nicht-partiellen Event, bis der Runner es gespeichert hat. Vor dem Tool-Aufruf ist der FunctionCall also schon in der
Session. Partielle Events (SSE-Streaming) laufen ohne Warten durch und werden nicht gespeichert.

**Belegt durch die Demo** (gekürzt, Nachricht 1):

```text
  [plugin] on_user_message  invocation=e-d793f0e9-...
EVENT author='user' type=text+FINAL                 ← yield_user_message=True
  [plugin] before_run
  [plugin] before_agent     agent=shopping_agent
  [plugin] before_model     contents=1
  [plugin] on_event         author=shopping_agent
EVENT author='shopping_agent' type=function_call   add_to_shopping_list({'item': 'Milch'})
  [plugin] before_tool      add_to_shopping_list(...)   ← erst NACH dem Speichern des FC-Events
  [plugin] on_event
EVENT type=function_response  state_delta {'shopping_list': ['Milch'], 'user:last_item': 'Milch'}
  [plugin] before_model     contents=3
EVENT type=text+FINAL  "Ich habe Milch auf deine Einkaufsliste gesetzt."
      state_delta {'last_answer': '...'}           ← output_key
  [plugin] after_run
```

Bei Nachricht 2 sieht das Modell `contents=5` bzw. `7`: Die History stammt aus der gespeicherten Session.
Am Ende hat die Session 8 Events (2 × User, FC, FR, Text). Der State lautet
`{'shopping_list': ['Milch','Brot'], 'last_answer': ..., 'user:last_item': 'Brot'}`.
`temp:scratch` fehlt, so wie erwartet.

### 3.4 Session & State

**Rollen der Services**
- **`BaseSessionService`** (`sessions/base_session_service.py:62`): `create_session` / `get_session` / `list_sessions` /
  `delete_session` / `append_event`. Hält Events und State und ist das Einzige, was der Runner zwingend braucht.
- **`BaseArtifactService`** (`artifacts/base_artifact_service.py:85`): versionierte Dateien pro App/User/Session.
  Der Runner reicht ihn nur in den `InvocationContext` weiter (`runners.py:2139`). Er speichert selbst nur bei der
  deprecated Option `save_input_blobs_as_artifacts` (`1657-1683`) und bei `rewind_async`.
- **`BaseMemoryService`** (`memory/base_memory_service.py:44`): `add_session_to_memory` und `search_memory`, also
  sitzungsübergreifendes Langzeitgedächtnis. **Der Runner schreibt nie selbst ins Memory.** Ein Aufruf von
  `add_session_to_memory` findet sich nur in `agents/context.py:751-770`. Man muss ihn selbst auslösen, z. B. in einem
  `after_agent_callback`. Gelesen wird über Tools wie `load_memory` / `preload_memory`. Der API-Server bietet dafür
  einen eigenen Endpoint `PATCH /apps/{app}/users/{user}/memory` (`cli/api_server.py:2249`).

**Wo der State geändert wird**
1. **Schreiben:** `Context` legt einen `State` über `session.state` an, dessen `delta` **dasselbe Dict** ist wie
   `event_actions.state_delta` (`agents/context.py:165-178`). `State.__setitem__` schreibt in beide (`sessions/state.py:131-140`).
2. **Ans Event hängen:** Das Function-Response-Event bekommt `actions=tool_context.actions` (`flows/llm_flows/tools/_caller.py:400-406`).
   Der Kommentar dort sagt ausdrücklich: „State deltas are not applied here … applied later when the session service
   processes the events“ (`_caller.py:663-665`). Workflow-Knoten hängen ihre Deltas in `_node_runner.py:488-505` an (`_flush_deltas`).
3. **Persistieren:** `BaseSessionService.append_event` (`base_session_service.py:165-179`):
   - `partial` → wird ignoriert,
   - `temp:`-Keys → nur in die Session im Speicher, dann aus dem Delta entfernt (`229-257`),
   - der Rest → `_update_session_state` + `session.events.append` (`206-210`, `259-264`).
4. **Präfixe** (`sessions/state.py:96-98`): `app:` gilt für alle User der App, `user:` für alle Sessions eines Users,
   ohne Präfix für die Session, `temp:` nur für die Invocation. Der In-Memory-Service sortiert sie in getrennte Dicts
   (`in_memory_session_service.py:391-406`) und führt sie bei `get_session` wieder zusammen (`_merge_state`, `245-262`).
5. Ein `state_delta` des Aufrufers in `run_async` hängt am User-Event (`runners.py:697-698`).

**Implementierungen außer In-Memory** (alle in 2.15.0 enthalten):

| Service | Implementierungen |
|---|---|
| Session | `DatabaseSessionService` (SQLAlchemy, `sessions/database_session_service.py:329`), `SqliteSessionService` (`sqlite_session_service.py:203`), `VertexAiSessionService` (`vertex_ai_session_service.py:152`), `BufferedSessionService` (Wrapper mit Hintergrund-Schreibern, `_buffered_session_service.py:101`) |
| Artifact | `GcsArtifactService` (`gcs_artifact_service.py:122`), `FileArtifactService` (`file_artifact_service.py:360`) |
| Memory | `VertexAiMemoryBankService` (`vertex_ai_memory_bank_service.py:182`), `VertexAiRagMemoryService` (`vertex_ai_rag_memory_service.py:169`), `SqliteMemoryService` (privat, `_sqlite_memory_service.py:148`) |

### 3.5 Erweiterungspunkte

**Plugins** (global für die ganze App, `plugins/base_plugin.py`):

| Hook | Wo der Runner bzw. das Framework ihn aufruft | Kann eingreifen? |
|---|---|---|
| `on_user_message_callback` (`114`) | `_node_runner_utils.py:163` | Nachricht ersetzen |
| `before_run_callback` (`136`) | `_node_runner_utils.py:219` | `Content` zurückgeben → Kurzschluss |
| `on_event_callback` (`155`) | `runners.py:821` / `1520` | Event ersetzen (wird mit dem Original zusammengeführt, `_get_output_event`, `1477-1510`) |
| `after_run_callback` (`174`) | `utils/_runner_utils.py:275` | nur Benachrichtigung |
| `before/after_agent_callback` (`198/217`) | `agents/base_agent.py:665/686` | Agent überspringen / Antwort ersetzen |
| `before/after_model_callback` (`233/253`), `on_model_error_callback` (`272`) | `flows/llm_flows/core/_finalizer.py:215/338/522` | Request ändern, Response ersetzen, Fallback |
| `before/after_tool_callback` (`306/330`), `on_tool_error_callback` (`357`) | `flows/llm_flows/tools/_caller.py:525/619/552` | Tool-Ergebnis vorgeben oder ersetzen |
| `on_agent_error_callback` (`392`), `on_run_error_callback` (`412`) | `utils/_runner_utils.py:105-124` | **nur Benachrichtigung**: Die Exception wird immer erneut geworfen |

Der `PluginManager` setzt auf Early Exit: Das erste Plugin, das etwas anderes als `None` zurückgibt, gewinnt
(`plugins/plugin_manager.py:85`, `301-342`). Agent-Callbacks (`before_model_callback=` usw. am `LlmAgent`) gelten nur
für einen Agenten. Plugins gelten global und laufen **vor** ihnen. **(Reihenfolge laut ADK-Doku, im Code nur für
`before_agent` nachgesehen)**

**Fertige Plugins** (`plugins/`): `LoggingPlugin`, `DebugLoggingPlugin`, `BigQueryAgentAnalyticsPlugin`,
`ReflectRetryToolPlugin`, `SaveFilesAsArtifactsPlugin`, `ContextFilterPlugin`, `GlobalInstructionPlugin`, `AutoTracingPlugin`.

**Weitere Erweiterungspunkte im Runner:** Unterklassen können `_new_invocation_context` bzw. `_create_invocation_context`
überschreiben. Der Docstring nennt sie ausdrücklich „extension point that subclasses override“ (`2086-2116`).

**Was man selbst bauen müsste:**
- **Eigene Persistenz:** `BaseSessionService` ableiten. Wichtig ist, `append_event` über `super().append_event`
  laufen zu lassen, sonst fehlen die `temp:`-Behandlung und die State-Anwendung. Für parallele Writer muss man
  `StaleSessionError` werfen, so wie `DatabaseSessionService` (`database_session_service.py:1058-1074`).
- **Logging/Observability:** Spans für Invocation, Agent, Modell und Tool liefert der Runner schon
  (`telemetry/_instrumentation.record_invocation`, `runners.py:1381`, `_node_runner_utils.py:313`). Exporter, Metriken,
  Kosten und Alerting baut man selbst, als Plugin (`on_event`, `after_model` mit `usage_metadata`) oder per OTel-Setup.
- **Auth:** Der Runner prüft **nichts**. `user_id` und `session_id` sind einfache Strings vom Aufrufer.
  `credential_service` ist nur für **Tool-Credentials** gedacht (OAuth-Flows von Tools, `requested_auth_configs`,
  `agents/context.py:695`), nicht für die Authentifizierung von Nutzern.

### 3.6 Fehler & Nebenläufigkeit

**Exceptions:** Der Lifecycle-Kontextmanager `_run_invocation_lifecycle` (`utils/_runner_utils.py:193-293`) unterscheidet
fünf Ausgänge (Docstring `206-224`):
- **normal:** `after_run`, dann Compaction,
- **`GeneratorExit`, oder der Aufrufer hört bei `run()` früher auf:** kein Abort, `after_run` läuft, keine Compaction,
  offene Long-Running-Calls bleiben resumable,
- **fremdes `CancelledError`:** die Invocation wird als aborted markiert und versiegelt (synthetische Abort-Events für
  offene FunctionCalls, `runners.py:887-912`), kein `after_run`,
- **`Exception`:** `on_run_error_callback`, erneut werfen, kein `after_run`,
- **sonstige `BaseException`:** versiegeln, erneut werfen.

Eine Exception aus dem Agent-Task kommt erst **nach** dem Leeren der Queue an, und zwar über `_cleanup_root_task`
(`runners.py:883-885`). Der Aufrufer bekommt also zuerst alle bis dahin gespeicherten Events.

**Abbruch:** Mit `abort_signal: asyncio.Event` lässt sich die Invocation kooperativ stoppen. `_consume_event_queue` wartet
gleichzeitig auf die Queue und auf das Signal (`runners.py:790-803`). Danach verwirft es den Rest der Queue (`781-786`).

**Parallele Sessions:** `run_async` hat keinen gemeinsamen Zustand pro Aufruf, jede Invocation hat ihren eigenen
`InvocationContext`. Der Docstring sagt ausdrücklich, dass neue `run_async`-Aufrufe parallel starten dürfen (`1147-1149`).
Verschiedene Sessions sind damit unabhängig.

**Risiken im Produktivbetrieb:**
1. **Parallele Aufrufe auf derselben Session:** Der Runner sperrt nichts. Jeder Aufruf arbeitet mit seiner eigenen
   Kopie der Session (In-Memory: `_copy_session`, `in_memory_session_service.py:240`). Zwei parallele Turns sehen die
   Events des jeweils anderen also nicht im Modell-Kontext. **(Vermutung, aus dem Code abgeleitet)** Erst persistente
   Services erkennen den Konflikt (`StaleSessionError`), und dann muss **der Aufrufer** ihn behandeln.
   Gegenmaßnahme: eine Sperre oder Queue pro Session in der eigenen Anwendung.
2. **`InMemorySessionService`** ist laut Docstring „not suitable for multi-threaded production environments“
   (`in_memory_session_service.py:86-87`). Bei mehreren Instanzen (Cloud Run) geht der State bei jedem Neustart oder Scale-out verloren.
3. **Sync `run()`:** ein Thread und eine Event-Loop pro Aufruf; für Server-Last ungeeignet (`1020-1022`).
4. **`BufferedSessionService`** meldet Schreibfehler erst beim **nächsten** `append_event` (`_buffered_session_service.py:102-108`).
   Die Antwort kann also schon beim Nutzer sein, ohne gespeichert zu sein.
5. **Compaction nach der Invocation** läuft, solange der Generator noch offen ist (`run_async`-Docstring `1144-1149`).
   Der Aufrufer wartet also länger, als die Antwort braucht.
6. **`run_live` ist experimentell** (`1747-1749`). API und Verhalten können sich ändern.

### 3.7 Vergleich mit dem ADK API Server

`get_fast_api_app` (`cli/fast_api.py:107`) baut die Services aus URIs zusammen (`cli/fast_api.py:278-307`,
Fabrik in `cli/utils/service_factory.py:179`). Der `ApiServer` erzeugt dann **einen gecachten `Runner` pro App**
(`cli/api_server.py:1228-1306`, `_create_runner` `1339-1349`). Jeder HTTP-Request ruft einfach `runner.run_async` auf:

| Endpoint | Zeile | Runner-Nutzung |
|---|---|---|
| `POST /run` | `2285` | `run_async` als `worker_task`; sammelt alle Events und gibt eine JSON-Liste zurück |
| `POST /run_sse` | `2377` | `run_async` in einem Producer-Task → Queue → Server-Sent Events. Prüft die Session **vor** dem 200, damit 404 korrekt ankommt |
| `WS /run_live` | `2600` | `runner.run_live` (`2687`) |
| Session/Artifact/Memory-CRUD | `1837-2282` | direkt an die Services, ohne Runner |

**Was man im API Server geschenkt bekommt:**
- HTTP/SSE/WebSocket-Transport und Session-CRUD-Endpoints
- Abbruch bei Client-Disconnect (`_monitor_client_disconnect`, `cli/api_server.py:514`) über `abort_signal`, und
  Status 499 bei `/run`
- Services per URI: `sqlite://`, `postgresql://`, `agentengine://`, `gs://`
- **Default ohne URI:** SQLite pro Agent in `.adk/`, nicht In-Memory (`service_factory.py:262-267`). Mit
  `GOOGLE_CLOUD_AGENT_ENGINE_ID` automatisch Vertex-Sessions (`service_factory.py:95-98`)
- CORS (`api_server.py:1575-1583`), `/health`, `/version`, Agent-Loader mit Hot-Reload, Plugins per `--extra_plugins` /
  `plugins.yaml` (BigQuery-Analytics, `1250-1260`)
- Cloud-Trace/OTel-Export per Flag
- Credential-Secrets werden in Logs geschwärzt (`_redact_credential_secrets`)
- Optional Dev-UI, Eval-Endpoints (`DevServer`) und A2A

**Was man beim reinen Runner selbst baut:** Transport (HTTP, Queue, Pipeline), Sessions anlegen und auflisten,
Disconnect-Erkennung und `abort_signal`, Services konfigurieren, Lebenszyklus (`runner.close()`), Logging und Export.

**Was keiner von beiden liefert:**
- **Nutzer-Authentifizierung und Autorisierung:** Die Endpoints nehmen `user_id` aus dem Pfad oder Body. Wer an den
  Server kommt, kann jede Session jedes Users lesen. **(aus den Routen abgeleitet; keine Auth-Dependency in
  `api_server.py` gefunden)**
- Sperren pro Session, Rate Limiting, Quotas, Mandantentrennung

Das eigene Projekt (`app/handlers/agent_team_handler.py:96-105`) ist ein Beispiel für den Runner-Weg: Es baut pro Agent
einen `Runner` mit eigenem Session-Handler, GCS-Artifacts und optional Memory Bank, und die Chat-UI ist selbst gebaut.

---

## 4. Was übernimmt der Runner, was muss ich selbst bauen?

| Thema | Runner (2.15.0) | Selbst bauen / konfigurieren |
|---|---|---|
| Agent-Ausführung, Tool-Schleife, Agent-Routing | ✅ (`_find_agent_to_run`, Node-Runtime) | – |
| Event-Stream an den Aufrufer | ✅ Async-Generator | Transport (HTTP/SSE/WS/Queue) |
| Events und State speichern | ✅ ruft `append_event` für jedes nicht-partielle Event auf | **Session-Persistenz wählen und betreiben:** DB, Vertex oder eigener `BaseSessionService` |
| `temp:`/`user:`/`app:`-Scopes | ✅ im `BaseSessionService` | – |
| Sessions anlegen, auflisten, löschen | ⚠️ nur `auto_create_session` | Session-Verwaltung und API |
| Artifacts | ⚠️ nur weitergereicht | Service wählen (GCS/File), Lebensdauer, Löschen |
| Langzeit-Memory | ❌ wird nie automatisch geschrieben | `add_session_to_memory` auslösen, Memory-Service betreiben |
| Plugins und Callbacks | ✅ vollständiger Hook-Lifecycle | eigene Plugins (Guardrails, PII, Kosten) |
| Tracing | ✅ OTel-Spans für Invocation, Agent, Modell, Tool | Exporter, Dashboards, Alerting, Kosten-Metriken |
| Fehler und Abbruch | ✅ Lifecycle, `abort_signal`, Abort-Versiegelung, Resume | Retry-Strategie, Timeouts, Client-Disconnect → `abort_signal` |
| Compaction und Context-Cache | ✅ per `App`-Config | Konfiguration und Tuning |
| Rewind | ✅ `rewind_async` | UI und Policy dafür |
| **Nutzer-Auth / AuthZ** | ❌ (`user_id` ist ein einfacher String) | **komplett selbst**: Identität → `user_id`, Zugriff auf Sessions prüfen |
| Tool-OAuth | ⚠️ `credential_service` + `requested_auth_configs` | Credential-Store, OAuth-Callback-Flow |
| Parallele Turns pro Session | ❌ keine Sperre | Sperre oder Queue pro Session, `StaleSessionError` behandeln |
| Skalierung (mehrere Instanzen) | ❌ (Runner selbst hat keinen Zustand) | externer Session-Store, Load Balancer, Autoscaling |
| Rate Limits, Quotas, Kostenkontrolle | ⚠️ nur `RunConfig.max_llm_calls` | Quotas pro User, Budget-Wächter |
| Ressourcen aufräumen | ✅ `close()` / `async with` | beim Shutdown aufrufen |

✅ übernimmt der Runner · ⚠️ teilweise · ❌ nicht

---

## 5. Erkenntnisse, Überraschungen und offene Fragen

**Erkenntnisse und Überraschungen**
1. **Zwei Ausführungspfade in einer Klasse.** Ein Root-`LlmAgent` läuft in 2.15 über die neue Node- und Workflow-Runtime
   (`_node_runner_utils.run_node_async`). Eigene `BaseAgent`-Subklassen nutzen noch den alten Pfad `_exec_with_plugin`.
   Ein TODO kündigt an, ihn zu entfernen (`runners.py:1238-1239`). Wer den Runner ableitet oder Interna patcht, muss
   beide Pfade kennen.
2. **Erst speichern, dann weitergeben – und der Agent wartet.** Jedes nicht-partielle Event wird gespeichert, *bevor* der
   Aufrufer es bekommt, und der Agent arbeitet erst weiter, wenn das passiert ist (`_enqueue_event` + `processed`).
   Das macht die Session konsistent, aber jeder Event-Schritt hängt von der Schreiblatenz des Session-Stores ab
   (z. B. Vertex oder Cloud SQL).
3. **State ist eventbasiert.** `tool_context.state[...] = x` ändert zunächst nur das `state_delta` des Events.
   Persistiert wird es erst in `append_event`. `temp:`-Keys sieht man zwar in der Invocation, gespeichert werden sie aber
   nie. Die Demo zeigt das: `temp:scratch` fehlt in Event und Session.
4. **Memory wird nicht automatisch geschrieben.** Ein `memory_service` am Runner allein bewirkt nichts.
   `add_session_to_memory` muss man selbst auslösen.
5. **Kleine Eigenheiten:** Das User-Event mit `yield_user_message=True` meldet `is_final_response() == True`. Für die
   Anzeige sollte man also zusätzlich auf `author != 'user'` filtern. Außerdem läuft das User-Event **nicht** durch
   `on_event_callback`. Ein Audit-Plugin muss dafür `on_user_message_callback` verwenden.

**Offene Fragen für die Diskussion**
- Wie verhindern wir parallele Turns auf derselben Session im eigenen Server: mit einer Sperre pro Session, einer Queue,
  oder optimistisch mit `StaleSessionError` und Retry?
- Lohnt sich `BufferedSessionService` (niedrigere Latenz) gegen das Risiko, dass ein Schreibfehler erst später sichtbar
  wird?
- Wo gehört die Zuordnung „angemeldeter User → `user_id`“ hin: in eine Middleware vor dem Runner oder in ein Plugin
  (`before_run` als Guard)?
- Ab welchem Punkt ist der Mehraufwand des Runners gegenüber `get_fast_api_app` mit eigener Auth-Middleware oder der
  verwalteten Agent Runtime gerechtfertigt?
- Wie stabil ist die Node-Runtime-API (`Workflow`, `mode='task'`) über die 2.x-Releases? Viele Interna sind privat
  (`_run_node_internal`, `_event_queue`).

---

## 6. Abgleich mit google-adk 2.14.1

Die Prüfung bezieht sich auf `google-adk` **2.14.1** (`pyproject.toml`: `>=2.14.1`); das Projekt hat 2.15.0
installiert. Dieser Abschnitt zeigt, was von der Analyse für 2.14.1 gilt und was nicht.

**Vorgehen (2026-12-11):**
- Das Wheel `google_adk-2.14.1-py3-none-any.whl` von PyPI geladen (SHA-256 `a92783e9…71a41a3`, gleich wie auf
  PyPI angegeben) und Datei für Datei mit 2.15.0 verglichen: alle Dateien, auf die diese Analyse verweist.
- Die Demo [runner_demo.py](runner_demo.py) unverändert in einem eigenen venv mit `google-adk==2.14.1`
  (`google-genai` 2.34.0) ausgeführt, gegen Vertex AI mit `gemini-3.5-flash`.

### 6.1 Ergebnis

**Die Kernaussagen gelten für 2.14.1 unverändert.** Der Runner ist in beiden Versionen gleich aufgebaut:
dieselben Einstiegspunkte, dieselbe Verzweigung in `run_async` (Root-`LlmAgent` und andere `BaseNode` über
`_run_node_async`, eigene `BaseAgent`-Subklassen über `_exec_with_plugin`), dieselbe Event-Schleife
„`on_event_callback` → `append_event` → `yield` → `processed.set()`“, dieselbe Backpressure, dasselbe
State-Modell und dieselben Plugin-Hooks.

Ohne jede Änderung zwischen den Versionen sind: `agents/context.py`, `agents/_agent_router.py`, `apps/app.py`,
`plugins/plugin_manager.py`, `workflow/_node_runner_utils.py`, `flows/llm_flows/tools/_caller.py`,
`live/_runner_utils.py`, `sessions/state.py`, `artifacts/base_artifact_service.py`,
`artifacts/gcs_artifact_service.py`, `memory/base_memory_service.py`, `cli/utils/service_factory.py`.
In `runners.py` unterscheidet sich nur die Abbruchlogik (10 Zeilen, siehe 6.2, Punkt 2).

**Die Demo verhält sich unter 2.14.1 gleich wie in Abschnitt 3.3:** gleiche Reihenfolge
`on_user_message` → User-Event → `before_run` → `before_agent` → `before_model` → `on_event` → FunctionCall-Event →
`before_tool` → FunctionResponse-Event → … → `after_run`; das Modell sieht `contents=1`, `3`, `5`, `7`; am Ende
8 Events und der State `{'shopping_list': ['Milch', 'Brot'], 'last_answer': …, 'user:last_item': 'Brot'}`.
`temp:scratch` fehlt auch hier.

```text
=== USER: Setz bitte Milch auf meine Einkaufsliste.          (google-adk 2.14.1)
  [plugin] on_user_message  invocation=e-6d9250d7-...
EVENT author='user' type=text+FINAL
  [plugin] before_run
  [plugin] before_agent     agent=shopping_agent
  [plugin] before_model     contents=1
  [plugin] on_event         author=shopping_agent
EVENT author='shopping_agent' type=function_call   add_to_shopping_list({'item': 'Milch'})
  [plugin] before_tool      add_to_shopping_list({'item': 'Milch'})
EVENT type=function_response  state_delta {'shopping_list': ['Milch'], 'user:last_item': 'Milch'}
  [plugin] before_model     contents=3
EVENT type=text+FINAL  "Ich habe Milch auf deine Einkaufsliste gesetzt."
  [plugin] after_run
```

### 6.2 Unterschiede

| # | Thema | 2.14.1 | 2.15.0 | Betroffene Stellen dieser Analyse |
|---|---|---|---|---|
| 1 | `BufferedSessionService` | **gibt es nicht**; ebenso fehlen `BaseSessionService.append_events` und `flush_session`. `flush()` gibt es schon (`sessions/base_session_service.py:187`), `close()` ruft es auf (`runners.py:2306`) | neuer Wrapper, der Session-Schreibvorgänge im Hintergrund ausführt (`sessions/_buffered_session_service.py`) | 3.5 (Tabelle, Zeile „Session“), 3.6 Risiko 4, offene Frage zu `BufferedSessionService`: gelten nur für 2.15 |
| 2 | Abbruch durch fremdes `CancelledError` | versiegelt **alle** offenen FunctionCalls der Invocation mit Abort-Events | lässt Calls offen, auf die noch ein Interrupt wartet (Bestätigung, Credential-Anfrage, `_guarded_call_ids` in `utils/_runner_utils.py`), damit die Invocation fortgesetzt werden kann (Parameter `keep_open`) | 3.6 „Exceptions“. **(Vermutung)** In 2.14.1 lässt sich eine wartende Tool-Bestätigung nach einem Abbruch nicht mehr fortsetzen |
| 3 | `InMemorySessionService.append_event` | speichert das übergebene Event-**Objekt** selbst und die State-Deltas ohne Kopie | speichert tiefe Kopien (ausser mit Feature `IN_MEMORY_SESSION_SERVICE_LIGHT_COPY`) | 3.4/3.6: Ändert der Aufrufer ein Event nach `append_event`, ändert sich in 2.14.1 auch die gespeicherte History. `get_session` liefert in beiden Versionen eine Kopie |
| 4 | Verschachtelte Runs über `AgentTool` | `include_plugins` gibt es schon, aber kein Feld, das den inneren Run dem Aufruf zuordnet | `InvocationContext._parent_invocation_id` ordnet den inneren Run dem Tool-Aufruf zu (nur mit `include_plugins`) | 3.5 Plugins: Laut Docstring des neuen Felds behandeln Plugins einen Run ohne diese Zuordnung als eigenständige Invocation; in 2.14.1 gilt das für jeden `AgentTool`-Run. Betrifft dieses Projekt: Der Summarizer nutzt `AgentTool` |
| 5 | Interrupts in Workflow-Knoten | bei `NodeInterruptedError` eines dynamischen Kindknotens stehen nur dessen eigene Interrupt-IDs im Kontext | übernimmt zusätzlich die Interrupt-IDs der Tool-Aufrufe (`exc.interrupt_ids`, `workflow/_node_runner.py`) | **(Vermutung)** In 2.14.1 kann ein Interrupt aus einem Tool-Aufruf in einem dynamischen Kindknoten verloren gehen |
| 6 | `DatabaseSessionService` | Sperre pro Session | zusätzlich Sperren für den geteilten `app:`/`user:`-State (`_with_shared_state_locks`) | 3.6 Risiko 1: Die Erkennung veralteter Sessions (`StaleSessionError`) gibt es in beiden Versionen |
| 7 | ADK API Server | Typen `BaseAgent`, Hilfsfunktion `_set_telemetry_context_if_needed` | Typen `BaseNode`, Hilfsfunktion entfernt | 3.7: Ablauf, CORS und Abbruch bei Client-Disconnect sind gleich |

Weitere Änderungen in `sessions/database_session_service.py`, `memory/vertex_ai_rag_memory_service.py` und
`cli/api_server.py` betreffen Interna dieser Dienste, nicht den Ablauf im Runner.

### 6.3 Zeilenangaben für 2.14.1

Bei gleichem Inhalt verschieben sich nur die Zeilen. In `runners.py` gilt: Bis Zeile 886 sind die Nummern in
beiden Versionen gleich. `_synthesize_abort_events_if_needed` (`887-912`) ist in 2.14.1 sechs Zeilen kürzer, und
**ab Zeile 913 ist jede Nummer in 2.14.1 um 6 kleiner** (z. B. `run_async` `1177-1393` → `1171-1387`). Das gilt
auch für die Nummern ohne Dateinamen in den Abschnitten 3.1–3.7, die sich auf `runners.py` beziehen. Die übrigen
Stellen, deren Nummer sich ändert:

| 2.15.0 | 2.14.1 |
|---|---|
| `runners.py:887-912` (Abort versiegeln) | `runners.py:887-906` |
| `runners.py:967` / `1130` / `1381` | `961` / `1124` / `1375` |
| `runners.py:1189-1236`, `1238-1239` | `1183-1230`, `1232-1233` |
| `runners.py:1779-1809` (`_find_agent_to_run`) | `1773-1803` |
| `runners.py:2090-2155`, `2139`, `2336` | `2084-2149`, `2133`, `2330` |
| `agents/invocation_context.py:514-535` (`_enqueue_event`) | `503-524` |
| `workflow/_node_runner.py:488-505` (`_flush_deltas`) | `490-507` |
| `utils/_runner_utils.py:105-124` / `193-293` / `275` | `101-120` / `146-239` / `221` |
| `sessions/in_memory_session_service.py:86-87` / `240-243` / `391-406` | `75-76` / `230-233` / `364-379` |
| `sessions/database_session_service.py:329` / `1058-1074` | `318` / `995-1011` |
| `sqlite_session_service.py:203`, `vertex_ai_session_service.py:152` | `201`, `151` |
| `vertex_ai_memory_bank_service.py:182` | `181` |
| `cli/api_server.py:514` / `1228-1306` / `1575-1583` / `2249` | `512` / `1215-1320` / `1588-1596` / `2275` |
| `cli/fast_api.py:278-307` | `289-318` |
| `sessions/_buffered_session_service.py:101-108` | gibt es nicht (6.2, Punkt 1) |

Alle anderen Zeilenangaben dieser Analyse sind in 2.14.1 gleich. Zuordnung per Zeilenvergleich (`difflib`) der
beiden Wheels; bei Bereichen sind Anfang und Ende zugeordnet, Änderungen dazwischen stehen in 6.2.
