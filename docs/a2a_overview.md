# A2A (Agent2Agent) – kompakte Übersicht für das Projekt

Stand: `a2a-sdk` **0.3.26** (aus `uv.lock`, in `pyproject.toml` als `a2a-sdk>=0.3.4,<0.4.0`) und
`google-adk` **2.14.1**. Alle Angaben sind im installierten Quellcode dieser Versionen geprüft;
Pfade sind relativ zu `site-packages/`. Ein Probelauf ohne LLM-Aufruf (`to_a2a` + `TestClient`)
hat Pfade und Agent Card zur Laufzeit bestätigt.

## 1. Grundidee: A2A vs. MCP

| | MCP | A2A |
|---|---|---|
| Wer spricht mit wem | Agent ↔ **Tool/Datenquelle** | Agent ↔ **Agent** |
| Gegenstelle ist | deterministische Funktion mit Schema | eigenständiger Agent mit eigenem LLM, eigenen Tools, eigenem Zustand |
| Einheit der Arbeit | Tool-Call → Ergebnis | **Task** mit Lebenszyklus, Nachrichten und Artefakten |
| Beschreibung | Tool-Liste (`tools/list`) | **Agent Card** (öffentliches JSON) |
| Transport (hier) | Streamable HTTP / STDIO | JSON-RPC 2.0 über HTTP (`preferredTransport: "JSONRPC"`) |

Kurz: Mit MCP *benutzt* ein Agent eine Fähigkeit, mit A2A *delegiert* er eine Aufgabe an einen
anderen Agenten, dessen Innenleben er nicht kennt.

## 2. Agent Card

- **Well-known-Pfad: `/.well-known/agent-card.json`** (`a2a/utils/constants.py:3`).
  Der alte Pfad `/.well-known/agent.json` (`:4`) wird noch bedient, loggt aber
  *"Deprecated agent card endpoint"* (im Probelauf gesehen).
- `AgentCard` (`a2a/types.py:1723`): `name`, `description`, `version`, `url` (RPC-Endpunkt),
  `protocol_version` (Default `'0.3.0'`), `preferred_transport`, `capabilities`, `skills`,
  `default_input_modes` / `default_output_modes`, `security_schemes`, `security`.
- `AgentSkill` (`types.py:134`): `id`, `name`, `description`, `tags`, `examples`,
  `input_modes`, `output_modes`, `security`.
- `AgentCapabilities` (`types.py:1089`): `streaming`, `push_notifications`,
  `state_transition_history`, `extensions`.
- Security: `APIKeySecurityScheme` (`types.py:28`, Felder `name`, `in_`, `description`) in
  `security_schemes` – nur **Beschreibung** für Clients, keine Durchsetzung (siehe Schritt 4).

## 3. Server-Seite im a2a-sdk

| Baustein | Aufgabe | verifiziert in |
|---|---|---|
| `AgentExecutor` | abstrakt: `execute(context, event_queue)`, `cancel(...)` – hier sitzt die Agent-Logik | `a2a/server/agent_execution/agent_executor.py:7` |
| `RequestContext` | eingehende Anfrage: `message`, `task_id`, `context_id`, `current_task`, `get_user_input()` | `a2a/server/agent_execution/context.py:20` |
| `EventQueue` | Executor schreibt Ergebnisse als Events (`enqueue_event`) | `a2a/server/events/event_queue.py:24` |
| `TaskUpdater` | Komfort: `start_work`, `add_artifact`, `complete`, `failed`, … | `a2a/server/tasks/task_updater.py:24` |
| `DefaultRequestHandler` | setzt JSON-RPC-Methoden (`message/send`, `tasks/get`, …) auf Executor + Store um | `a2a/server/request_handlers/default_request_handler.py:62` |
| `TaskStore` / `InMemoryTaskStore` | speichert Tasks (hier: nur im Speicher, geht bei Neustart verloren) | `a2a/server/tasks/inmemory_task_store.py:12` |
| `A2AStarletteApplication` | ASGI-App: Agent-Card-Route + RPC-Route (`build()`, `add_routes_to_app()`) | `a2a/server/apps/jsonrpc/starlette_app.py:43` |

## 4. Client-Seite

1. **Agent Card auflösen:** `A2ACardResolver(...).get_agent_card()` (`a2a/client/card_resolver.py:24,44`).
2. **Client erzeugen:** `ClientFactory.connect(agent=<URL|AgentCard>, client_config=ClientConfig(...))`
   (`a2a/client/client_factory.py:109`); `ClientConfig` u. a. mit `httpx_client`, `streaming`
   (`a2a/client/client.py`).
3. **Senden:** `client.send_message(message)` (`client.py:111`) liefert einen Strom von
   Antworten (Task bzw. Task-Updates oder eine direkte Message).
4. **Auslesen:** `Task.status.state` und `Task.artifacts[*].parts`; Helfer
   `a2a/utils/message.py:62` (`get_message_text`).

## 5. Datenmodell

- **Message** (`types.py:1436`): eine Nachricht `role` (`user`/`agent`) mit `parts`.
- **Task** (`types.py:1855`): `id`, `context_id`, `status` (mit `state`), `history`, `artifacts`.
- **TaskState** (`types.py:989`): `submitted → working → completed`; außerdem
  `input-required`, `auth-required`, `canceled`, `failed`, `rejected`, `unknown`.
- **Artifact** (`types.py:1372`): Ergebnis eines Tasks, besteht aus `parts`.
- **Part** (`types.py:1320`) = `TextPart` | `DataPart` (strukturiertes JSON) | `FilePart`
  (Bytes oder URI). Für die Bewertung des Critique-Agenten passt `DataPart` bzw. JSON-Text.

## 6. ADK-Integration (ADK 2.14.1)

**Agent als A2A-Server: `to_a2a`** – `google/adk/a2a/utils/agent_to_a2a.py:78`

```python
from google.adk.a2a.utils.agent_to_a2a import to_a2a
app = to_a2a(agent, host="0.0.0.0", port=7860, agent_card=my_card)  # Starlette-App für uvicorn
```

- Nimmt einen `BaseAgent` (z. B. `LlmAgent`) **oder** einen `Workflow`.
- Baut intern `Runner` mit In-Memory-Services, `A2aAgentExecutor`
  (`a2a/executor/a2a_agent_executor.py:58`), `InMemoryTaskStore` und – bei a2a-sdk 0.3.x –
  `DefaultRequestHandler` + `A2AStarletteApplication` (`google/adk/a2a/_compat.py:1001-1027`).
- Ohne `agent_card` erzeugt `AgentCardBuilder` (`a2a/utils/agent_card_builder.py:49`) die Card:
  `version` = `'0.0.1'`, `url` aus `protocol://host:port`, ein Skill pro Agent. Probelauf:
  Routen `/`, `/.well-known/agent-card.json`, `/.well-known/agent.json`.
- Parameter `security_schemes` gibt es; sie werden **ignoriert**, sobald eine eigene
  `agent_card` übergeben wird (Warnung in `agent_to_a2a.py:238-248`).

**Entfernten Agenten einbinden: `RemoteA2aAgent`** – `google/adk/a2a/agent/_remote_a2a_agent.py:695`

```python
from google.adk.a2a.agent import RemoteA2aAgent
critique = RemoteA2aAgent(name="critique_agent",
                          agent_card="http://localhost:7860/.well-known/agent-card.json",
                          httpx_client=client_with_api_key_header, timeout=60.0)
```

- `agent_card`: `AgentCard` oder URL/Pfad; `httpx_client` (für eigene Header wie `X-API-Key`),
  `timeout` (Default **600 s**, `_remote_a2a_agent.py:113`), `use_legacy=True` (Default).
- Ist ein `BaseAgent` und lässt sich damit wie jeder Agent verwenden (als Sub-Agent, `AgentTool`
  oder Workflow-Node). Als Node im Projekt geprüft (Probelauf in ADK 2.14.1 und 2.15.0):
  - `BaseAgent` ist in ADK 2.x ein `BaseNode` (`google/adk/agents/base_agent.py:126`); ein
    Agent-Node **ignoriert `node_input`** (`BaseAgent._run_impl`, `base_agent.py:378`).
  - Ohne Weiteres schickt er die Session-Historie (`_construct_message_parts_from_session`).
    `context_builder=(ctx, name, converter) -> (parts, context_id)` (`_remote_a2a_agent.py:748`)
    ersetzt das: das Projekt sendet genau eine Nachricht `<ORIGINAL>…<SUMMARY>…` aus dem State.
  - Erfolg: der nächste Node erhält den Antworttext (JSON) als `node_input`. Fehler
    (nicht erreichbar, Timeout, 401): **keine Exception**, sondern ein Event mit `error_message`;
    der nächste Node erhält `None`.
  - Eigene Header (z. B. `X-API-Key`) über
    `a2a_client_factory=ClientFactory(ClientConfig(httpx_client=…))`; `httpx_client=` ist deprecated.

**Schleifen im Graphen** (`google/adk/workflow/_graph.py`): Kanten mit Route
(`{"revise": node, "done": node}` bzw. `Edge(route=…)`); ein `FunctionNode` gibt
`Event(route=…, output=…)` zurück. Zyklen sind erlaubt, solange sie eine bedingte Kante enthalten
(`_detect_unconditional_cycles` in `workflow/utils/_graph_validation.py`). Ein `LlmAgent` als Node
(Default `single_turn`) übernimmt `node_input` als Benutzernachricht (`_llm_agent_wrapper.py:344-374`).

## 7. Ablauf im Projekt (Ziel von Schritt 5)

```mermaid
sequenceDiagram
    actor U as UI (Chat)
    participant S as Summarizer (ADK, Hauptprojekt)
    participant R as RemoteA2aAgent
    participant C as Critique-Agent (A2A-Server, Docker/HF)
    U->>S: Text oder Datei + "zusammenfassen"
    S->>S: Zusammenfassung erstellen (Gemini/Vertex AI)
    S->>R: Original + Zusammenfassung
    R->>C: GET /.well-known/agent-card.json (einmalig)
    R->>C: JSON-RPC message/send (X-API-Key)
    C->>C: LLM-as-a-Judge (Gemini-API, temperature 0)
    C-->>R: Task completed, Artifact = Bewertung (JSON)
    R-->>S: Bewertung als ADK-Event
    alt verdict = revise und Runden < 2
        S->>S: neue Zusammenfassung mit suggestions
    end
    S-->>U: finale Zusammenfassung + Score, Verdict, Issues, Runden
```

## 8. Doku vs. Code – Abweichungen

1. **Agent-Card-Pfad:** Ältere Doku/Beispiele nennen `/.well-known/agent.json`; im Code ist es
   `/.well-known/agent-card.json`, der alte Pfad ist deprecated.
2. **Import von `RemoteA2aAgent`:** Doku zeigt meist `google.adk.agents.remote_a2a_agent`;
   das ist nur noch ein Kompatibilitätsmodul (`google/adk/agents/remote_a2a_agent.py:14`),
   die Klasse liegt in `google.adk.a2a.agent`.
3. **Experimentell:** ADKs A2A-Teile (`A2aAgentExecutor`, `RemoteA2aAgent`, …) sind als
   experimentell markiert (`google/adk/a2a/experimental.py`); das A2A-Protokoll selbst nicht.
4. **Zwei SDK-Generationen:** ADK 2.14.1 enthält Code für a2a-sdk 1.x (Protobuf, andere Routen)
   *und* 0.3.x (`_compat.py`, Erkennung über `IS_A2A_V1`). Dieses Projekt nutzt 0.3.x; Beispiele
   für 1.x passen nicht.
5. **Version/Beispiele in der Card:** `to_a2a` hat keinen Parameter für `version` oder
   Skill-`examples`; dafür muss eine eigene `AgentCard` übergeben werden.
6. **Card-URL nur `https` oder Loopback:** `RemoteA2aAgent` lehnt
   `http://<anderer Host>/.well-known/agent-card.json` ab („must use https, or http on a loopback
   host“) – Docker lokal über `http://localhost:7860`, Hugging Face über `https`.
7. **`httpx_client` deprecated:** Doku-Beispiele übergeben `httpx_client=`; laut Code-Docstring
   ist `a2a_client_factory` der vorgesehene Weg.
8. **Agent als Workflow-Node:** Doku beschreibt `node_input`-Weitergabe allgemein; im Code nutzt
   nur `LlmAgent` (`single_turn`) das `node_input`, `RemoteA2aAgent` liest die Session bzw. den
   `context_builder`.
