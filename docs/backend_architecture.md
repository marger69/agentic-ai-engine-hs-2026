# Backend-Architektur – FastAPI und WebSocket-Chat

**Untersuchter Stand:** Arbeitskopie vom 2026-12-11 (Basis-Commit `9d326cf`), `fastapi` **0.165.0**,
`google-adk` **2.15.0**. Zeilenangaben beziehen sich auf diesen Stand. Eine Vermutung ist als
**(Vermutung)** markiert, alles andere ist im Code belegt.

Wie der ADK-`Runner` intern arbeitet, steht in [adk_runner/ADK_Runner_Analyse.md](adk_runner/ADK_Runner_Analyse.md).
Dieses Dokument beschreibt die Schicht darüber: wie die App eine Nachricht aus dem Browser zum
Runner bringt und die Antwort zurück in die UI schiebt.

---

## 1. Kurzfassung

Ein einziger FastAPI-Prozess liefert die Chat-Seite aus, stellt REST-Endpunkte für die Sidebar
bereit und führt alle Agenten aus. Der Chat selbst läuft über **eine WebSocket-Verbindung pro
Browser-Tab** (`/api/v1/ws/chat`). Pro Verbindung entsteht ein `AgentTeamHandler`, der für den
gewählten Agenten einen ADK-`Runner` baut. Eine Nutzernachricht geht als JSON über den Socket
hinein. Der Server ruft `runner.run_async(...)` auf und schickt jedes Event mit Text sofort als
`{"type": "partial" | "final", ...}` zurück, am Ende ein `{"type": "done"}`.

Echtes Token-Streaming gibt es nicht: `run_async` läuft ohne `RunConfig`, also mit
`StreamingMode.NONE`. Jedes Event ist eine fertige Nachricht. „Push“ heisst hier: Jedes Event wird
gesendet, sobald der Agent es erzeugt, und nicht erst am Ende des ganzen Turns.

---

## 2. Aufbau

```mermaid
flowchart LR
  B["Browser<br/>chat.html + chat.js"] -- "GET /, /static/*" --> F
  B -- "REST /api/v1/*" --> F
  B <-- "WebSocket /api/v1/ws/chat" --> F["FastAPI-App<br/>create_app()"]
  F --> WR["ws_router"] --> WCH["WebSocketConnectionHandler<br/>(Singleton)"]
  WCH -- "pro Verbindung" --> ATH["AgentTeamHandler"]
  ATH --> REG{{"agent_registry"}}
  ATH --> RUN["ADK Runner<br/>App + Plugins"]
  RUN --> SES[("SessionHandler<br/>(Singleton) bzw. privat")]
  RUN --> ART[("Artifact Service")]
  RUN --> MEM[("Memory Bank")]
  F --> AR["agent_router, knowledge_router,<br/>weather_risk_router, places_router,<br/>chat_translation_router"]
```

### 2.1 Start der App

| Schritt | Ort |
|---|---|
| `uvicorn agentic_ai_main:app`; das Modul ruft `configure_logging()` und `create_app()` auf | [agentic_ai_main.py](../agentic_ai_main.py) |
| `create_app()` baut die App: Lifespan (nur Logging), OpenTelemetry (no-op ohne `OTEL_ENABLED`), Weiterleitungen der alten Weather-Risk-Einstiege, Cache-Middleware, `/static`, Router, `/`, `/health` | [fastapi_app.py:53](../app/api/fastapi_app.py#L53) |
| `/` liefert `chat.html`; jede `/static/`-URL bekommt `?v=<mtime>`, damit der Browser nach einer Änderung kein altes `chat.js` behält | [fastapi_app.py:36](../app/api/fastapi_app.py#L36) |
| Middleware setzt `Cache-Control: no-cache` für `/` und `/static/*` | [fastapi_app.py:91](../app/api/fastapi_app.py#L91) |

Beim Start werden keine Agenten gebaut und keine Sessions angelegt. Das passiert erst, wenn sich
ein Browser verbindet.

### 2.2 Schichten

| Schicht | Aufgabe | Dateien |
|---|---|---|
| **Router** (`app/api/v1/`) | HTTP- und WebSocket-Endpunkte; dünn, nur Delegation und Validierung | `ws_router.py`, `agent_router.py`, `knowledge_router.py`, `weather_risk_router.py`, `places_router.py`, `chat_translation_router.py` |
| **Handler** (`app/handlers/`) | Verbindung, Protokoll, Runner und Sessions | `ws_connection_handler.py`, `agent_team_handler.py`, `agent_team_app.py`, `session_handler.py` |
| **Agenten** (`app/agent_repo/`) | Registry und Agenten bzw. Workflows | `agent_registry.py`, `*_agent/` |
| **Kontext-Dienste** (`app/context/`) | Artefakte, Memory Bank, OKF, RAG | `artifacts/`, `memory/`, `rag/`, … |

### 2.3 Endpunkte

| Methode und Pfad | Zweck |
|---|---|
| `GET /` | Chat-Seite |
| `GET /static/*` | JS, CSS, Locale-Dateien |
| `GET /health` | Health-Check (Cloud Run) |
| **`WS /api/v1/ws/chat`** | **Chat: Nachrichten hinein, Agent-Events hinaus** |
| `GET /api/v1/agents` | Agentenliste für die Sidebar (Name, Flags wie `has_memory`, `has_knowledge`, `has_rag`) |
| `GET /api/v1/artifacts`, `/artifacts/download` | Tab „Artefakte“ |
| `GET /api/v1/memories` | Tab „Gedächtnis“ |
| `GET/POST/DELETE /api/v1/rag/*` | Tab „RAG-Dokumente“ (404 ohne `RAG_ENABLED=true`) |
| `GET /api/v1/knowledge`, `/knowledge/doc` | Tab „Wissen“ (OKF) |
| `POST /api/v1/chat/translations` | Chat-Verlauf nach Sprachwechsel übersetzen |
| `GET /api/v1/places/search` | Ortssuche (Weather Risk) |
| `POST/GET /api/v1/weather-risk/...` | Weather-Risk-Workflow, u. a. `.../team/stream` als Server-Sent Events |

Die Sidebar-Tabs laden ihre Daten per REST, nicht über den WebSocket. Der WebSocket trägt nur den
Chat. Die Session-ID, die ein REST-Aufruf braucht (z. B. für Artefakte), kennt der Browser aus der
WebSocket-Nachricht `agent_ready`.

---

## 3. Die WebSocket-Verbindung

### 3.1 Protokoll

Alle Nachrichten sind JSON-Texte ([ws_connection_handler.py:48-56](../app/handlers/ws_connection_handler.py#L48-L56)).

| Richtung | Nachricht | Bedeutung |
|---|---|---|
| Client → Server | `{"action": "select_agent", "agent_id": "..."}` | Agent wechseln |
| Client → Server | `{"action": "new_session"}` | neue Session für den aktuellen Agenten |
| Client → Server | `{"action": "message", "message": "...", "files": [...], "ui_language": "de"}` | Chat-Nachricht, optional mit Dateien (Base64) |
| Client → Server | `{"message": "..."}` oder reiner Text | Kurzform, gilt als `message` |
| Server → Client | `{"type": "agent_ready", "agent_id": "...", "session_id": "..."}` | Agent bereit (nach Verbindung, Wechsel oder neuer Session) |
| Server → Client | `{"type": "partial" \| "final", "author": "...", "content": "..."}` | ein Agent-Event mit Text |
| Server → Client | `{"type": "done"}` | Turn beendet |
| Server → Client | `{"type": "error", "author": "system", "content": "..."}` | Fehler; die Verbindung bleibt offen |

### 3.2 Ablauf einer Nachricht

```mermaid
sequenceDiagram
    participant B as Browser (chat.js)
    participant W as WebSocketConnectionHandler
    participant H as AgentTeamHandler
    participant R as ADK Runner

    B->>W: WS connect /api/v1/ws/chat
    W->>W: ws.accept()
    W->>H: AgentTeamHandler(session_handler)
    H->>H: create_agent_team_runner(DEFAULT_AGENT_ID)
    W-->>B: agent_ready (agent_id, session_id)
    B->>W: {"action":"message", "message":"Hello!"} (stille Begrüssung)
    B->>W: {"action":"message", message, files, ui_language}
    W->>W: Sprachhinweis anhängen, Upload prüfen und speichern (Dokument-Agenten)
    W->>H: stream_agent_response(text, files)
    H->>R: run_async(user_id, session_id, new_message)
    loop jedes Event
        R-->>H: Event
        H->>H: Autor sichtbar? Text vorhanden?
        H-->>W: {"type": partial|final, author, content}
        W-->>B: send_json(...)
    end
    W-->>B: {"type":"done"}
```

**Schritt für Schritt:**

1. **Verbindung** ([ws_connection_handler.py:58-81](../app/handlers/ws_connection_handler.py#L58-L81)):
   `accept()`, neuer `AgentTeamHandler`, Runner für `DEFAULT_AGENT_ID` (Standard `greeting_agent`).
   Schlägt das fehl, kommt eine `error`-Nachricht, und der Socket wird geschlossen. Sonst folgt
   `agent_ready`.
2. **Empfangsschleife** ([ws_connection_handler.py:83-104](../app/handlers/ws_connection_handler.py#L83-L104)):
   `receive_text()`, JSON parsen (sonst gilt der Text als Nachricht), nach `action` verzweigen.
   Die Schleife ist sequenziell: Solange ein Turn läuft, liest der Server keine weitere Nachricht
   dieser Verbindung. Der Browser sperrt die Eingabe bis `done`.
3. **Nachricht vorbereiten** ([ws_connection_handler.py:148-206](../app/handlers/ws_connection_handler.py#L148-L206)):
   - Dokument-Agenten (Registry-Flag `documents`, z. B. Summarizer): Text höchstens 200 000
     Zeichen; der Upload wird in einem Thread extrahiert (`extract_upload`, PDF/TXT/MD) und als
     Artefakt der Session gespeichert.
   - Andere Agenten: Dateien werden aus Base64 dekodiert; defekte Anhänge werden übersprungen.
   - Beide Wege hängen den Antwortsprachen-Hinweis der UI-Sprache an (`with_language_hint`). Der
     Chat zeigt den Hinweis nicht.
4. **Runner aufrufen** ([agent_team_handler.py:241-287](../app/handlers/agent_team_handler.py#L241-L287)):
   `_build_user_content` macht aus Text und Dateien einen `Content` (Textdateien als Text-Part,
   Binärdateien als `inline_data`). Dann `runner.run_async(...)`.
5. **Filtern und senden:** Bei Workflows lässt `stream_authors` aus der Registry nur bestimmte
   Autoren durch. Beim `summary_review_agent` erreichen deshalb die Zwischen-Zusammenfassung und
   das Kritik-JSON die UI nicht. Jedes übrige Event mit Text wird sofort als `partial` oder `final`
   (`event.is_final_response()`) gesendet.
6. **Abschluss:** Nach dem letzten Event loggt der Handler die Session (Tool-Aufrufe, State-Keys;
   bei Dokument-Agenten ohne State-Inhalt), dann sendet der Verbindungs-Handler `done`.
7. **Fehler:** Eine Exception im Runner wird zu `{"type": "error"}` und beendet den Turn, nicht
   die Verbindung. Ein Abbruch durch den Browser (`WebSocketDisconnect`) wird nur geloggt.

### 3.3 Browser-Seite

[chat.js:555-690](../app/ui/js/chat.js#L555-L690):

| Ereignis | Reaktion |
|---|---|
| `connect()` | `ws://` bzw. `wss://` + `location.host` + `/api/v1/ws/chat`; kein zweiter Socket, solange einer offen ist |
| `onclose` | Reconnect mit exponentiellem Backoff: 1 s, 2 s, 4 s … höchstens 30 s, höchstens 10 Versuche, danach „Seite neu laden“ |
| `agent_ready` | Agent in der Sidebar markieren, Session-ID im Header. Beim ersten Connect eine stille Begrüssung („Hello!“), beim Wechsel eine Vorstellung; Agenten mit fester Begrüssung (Workflows) zeigen sie ohne LLM-Aufruf. Bei einem Reconnect passiert nichts weiter |
| `partial` / `final` | Text in die aktuelle Agent-Blase schreiben; die erste Nachricht des Turns legt die Blase an, jede weitere **ersetzt** ihren Inhalt (Markdown) |
| `done` | Eingabe freigeben, Antwort für die Übersetzung registrieren, Artefakt- und Gedächtnis-Tab neu laden, falls offen |
| `error` | Fehlermeldung im Chat, Eingabe freigeben |

Jede Nachricht trägt `ui_language` (`sendChatPayload`), damit der Agent in der UI-Sprache antwortet.

### 3.4 Sessions und Zustand pro Verbindung

| Objekt | Lebensdauer | Inhalt |
|---|---|---|
| `WebSocketConnectionHandler` | ganzer Prozess (Singleton) | Dict der offenen Verbindungen |
| `AgentTeamHandler` | eine WebSocket-Verbindung | aktueller Agent, Runner, Session-ID, private Session-Ablage |
| `session_handler` | ganzer Prozess (Singleton) | eine Session pro Agent (`agent_id → session_id`); `InMemorySessionService` oder `VertexAiSessionService` (`SESSION_BACKEND`) |
| private `SessionHandler` | eine Verbindung | nur Dokument-Agenten: eigener `InMemorySessionService`, damit hochgeladener Text die Verbindung nicht überlebt |

Folgen:
- Ein Reconnect findet für normale Agenten dieselbe Session wieder, der Verlauf bleibt.
- Beim Summarizer ist der Verlauf nach einem Reconnect weg; Artefakte bleiben.
- `select_agent` baut einen neuen Runner und nimmt die bestehende Session des Agenten auf.
- `new_session` verwirft die Session des aktuellen Agenten (bei Dokument-Agenten wird sie auch
  gelöscht) und baut einen neuen Runner.
- Alle Verbindungen teilen `config.USER_ID` (`user-12345`). Es gibt keine Anmeldung: Zwei Tabs mit
  demselben normalen Agenten schreiben in dieselbe Session.

Der Runner bekommt immer den gemeinsamen Artifact Service und, wenn der Agent ihn nutzt und er
verfügbar ist, den Memory-Bank-Service ([agent_team_handler.py:95-105](../app/handlers/agent_team_handler.py#L95-L105)).
Agenten ohne Dokument-Flag erhalten das Plugin `SaveFilesAsArtifactsPlugin`
([agent_team_app.py](../app/handlers/agent_team_app.py)).

---

## 4. Befunde

1. **Kein Token-Streaming.** `run_async` läuft ohne `run_config`; ADK nimmt dann `RunConfig()` mit
   `streaming_mode = StreamingMode.NONE` (`google/adk/agents/run_config.py:152`,
   `runners.py:1177`). Jedes Event ist eine vollständige Modellantwort. `partial` im Protokoll
   heisst deshalb „nicht das finale Event“ (z. B. Text eines Sub-Agenten vor der Endantwort),
   nicht „Teil einer Antwort“. Der Browser ersetzt den Blaseninhalt, was dazu passt. Folge: Bei
   langen Antworten sieht man bis zum Ende des Modellaufrufs nur den Tipp-Indikator. Mit
   `RunConfig(streaming_mode=StreamingMode.SSE)` kämen echte Teilstücke; dann müsste der Browser
   sie aneinanderhängen und ADKs abschliessendes Gesamt-Event erkennen, statt es doppelt anzuzeigen
   **(Vermutung, nicht ausprobiert)**.
2. **Toter Code.**
   - `AgentTeamHandler.get_agent_response` ([agent_team_handler.py:208](../app/handlers/agent_team_handler.py#L208))
     wird nirgends aufgerufen. Es nutzt das synchrone `runner.run` in einer `async`-Funktion und
     würde die Event-Loop blockieren, falls es je genutzt würde.
   - `_active_connections` wird nur befüllt und geleert, nie gelesen („for potential future
     broadcasting“).
3. **Ein LLM-Aufruf pro Seitenaufruf.** Die Begrüssung ist eine unsichtbare Nachricht „Hello!“ an
   den Agenten. Agenten mit fester Begrüssung sparen sich das.
4. **Keine Authentifizierung am WebSocket.** Jeder, der die URL erreicht, kann chatten, und alle
   teilen `USER_ID`. Für den lokalen Betrieb unkritisch; auf Cloud Run hängt es an der
   Zugriffsregel des Dienstes.
5. **Ein Turn blockiert die Verbindung.** Während `run_async` läuft, liest die Schleife nicht
   weiter. Ein Abbrechen-Knopf bräuchte einen eigenen Task für den Turn und eine
   `cancel`-Aktion im Protokoll.
6. **Diagramm korrigiert.** Das README-Diagramm „System architecture“ nannte den Pfad `/ws`; der
   echte Pfad ist `/api/v1/ws/chat`.

---

## 5. Tests

Das Protokoll ist über `TestClient.websocket_connect("/api/v1/ws/chat")` abgedeckt, z. B. in
[tests/test_artifact_service.py](../tests/test_artifact_service.py) (Upload als Artefakt),
[tests/test_summary_review_agent.py](../tests/test_summary_review_agent.py) (nur sichtbare
Workflow-Autoren erreichen den Chat) und [tests/test_summary_review_e2e.py](../tests/test_summary_review_e2e.py).
Die Browser-Seite prüft [tests/test_i18n_browser.py](../tests/test_i18n_browser.py) mit einem
Headless-Browser.
