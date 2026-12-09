# Weather Risk Intelligence Team – Systemerklärung für die FHNW

Diese Datei erklärt Funktionsweise und Architektur für eine Präsentation und Diskussion in der Klasse. Sie ist **didaktisch** gedacht. Installation, Konfiguration und Betrieb stehen in der technischen [README.md](README.md).

**Dokumentationswahrheit.** Beschrieben wird nur, was im Code existiert und getestet ist. Jede Aussage trägt eine Markierung:

| Markierung | Bedeutung |
|---|---|
| **IMPLEMENTED** | Code und automatisierte Tests vorhanden |
| **PROTOTYPE / SIMULATED** | läuft, aber mit simulierten Daten oder illustrativen Regeln |
| **PLANNED / POSSIBLE EXTENSION** | nicht implementiert |

> **Wichtig:** Das System ist ein Demonstrator und **kein produktives Entscheidungssystem**. Es gibt keine offizielle Wetterwarnung, keine Schadenprognose und keine Grundlage für Versicherungsentscheidungen ab. Beispiele mit simulierten Daten sind ausdrücklich als *illustrativ* gekennzeichnet.

---

## 1. Problemstellung

**Welches Problem wird gelöst?** Eine Wetteranzeige beantwortet: *„Wie wird das Wetter?"* Eine Versicherung fragt etwas anderes: *„Welche möglichen Auswirkungen könnte die Wettersituation haben, und welche Reaktionen wären sinnvoll?"* Das System baut diese Brücke von Wetterdaten zu einer vorsichtigen, nachvollziehbaren **Wetterrisikoanalyse mit versicherungsbezogener Einordnung**.

**Warum ist das interessant?** Wetterereignisse (Sturm, Hagel, Hitze, Starkregen) können Gebäude, Fahrzeuge und Infrastruktur betreffen und damit Schadenmanagement und Prävention. Die Aufgabe verbindet deterministische Regeln (Schwellenwerte), Interpretation (Sprachmodelle) und Verantwortung (Mensch entscheidet).

**Wetterinformation vs. versicherungsbezogene Wetterrisikoanalyse**

| | Wetterinformation | Versicherungsbezogene Wetterrisikoanalyse |
|---|---|---|
| Frage | Wie sind Temperatur, Wind, Niederschlag? | Welche Ereignisse sind relevant, was könnte betroffen sein, was fehlt uns? |
| Ergebnis | Werte | Ereignisse, Stufen, Hypothesen, Unsicherheiten, Vorschläge |
| Verantwortung | keine | Mensch gibt kritische Vorschläge frei |

Wichtig: **Wetterrisiko und Versicherungsrisiko sind getrennt.** Ein starkes Ereignis bedeutet nicht automatisch einen hohen Schaden. Das Versicherungsrisiko bleibt im System immer `UNKNOWN`, weil keine Daten zu Bestand, Deckung oder Schäden vorhanden sind (**IMPLEMENTED**: das Feld `insurance_risk` kann nur `UNKNOWN` sein).

**Warum ein Multi-Agent-System?** Es wurde als Architekturmuster *geprüft und umgesetzt*, um Verantwortlichkeiten zu trennen (Daten, Risiko, Versicherung, Schaden, Prävention, Kontrolle, Gegenprüfung). Ob es für dieses Problem nötig ist, diskutieren wir kritisch in Kapitel 20.

**Mehrwert gegenüber einer Wetteranzeige:** Eine nachvollziehbare Kette von Daten über Regeln und Interpretation bis zur menschlichen Freigabe, mit expliziten Unbekannten und Audit Trail.

---

## 2. Systemarchitektur

```mermaid
flowchart TB
    User([Benutzer]) --> FE[Chat /<br/>Weather Risk Management KI-Agent]
    FE -->|optional: Demo-Token| BE[Backend / API<br/>FastAPI Router]
    BE --> WF[Workflow Engine<br/>team.py: Code steuert den Ablauf]
    WF --> WP[[Weather Provider<br/>Open-Meteo via MCP oder simuliert]]
    WF -.->|optional| ML[(ML-Modell<br/>joblib)]
    WF --> AG[8 AI Agents<br/>Rollen + strukturierte Outputs]
    AG --> LLM{{LLM<br/>Gemini via ADK}}
    WF --> RT[Routing und Gates<br/>routing.py / gates.py]
    WF --> OBS[Observability<br/>structlog + Audit Trail]
    WF --> ST[(Speicher<br/>SQLite oder Cloud Storage)]
    WF --> HA{Menschliche Freigabe<br/>APPROVE / REJECT / REANALYSE}
    HA --> BE
    BE -->|Server-Sent Events| FE
```

**Schritt für Schritt**

1. Der *Benutzer* wählt im Chat unter `/` in der Agent-Liste den **Weather Risk Management Agent** (gleich eingebunden wie der Welcome Agent) und gibt einen Ort ein, z. B. «Bern». Datenquelle und Szenario (echt oder simuliert) wählt er über dem Eingabefeld. Der Chat zeigt jeden Workflow-Schritt live (Kapitel 25). Frühere Einstiege (`/agents/weather-risk`, `/weather-risk`, altes Dashboard) leiten auf den Agent um.
2. Das *Backend* prüft ein optionales Demo-Token (ohne konfiguriertes Token ist die API offen), legt den Workflow im *Speicher* an und startet die *Workflow Engine*.
3. Die Engine holt Daten vom *Weather Provider*. Der Provider ist austauschbar (Interface `WeatherProvider`).
4. Ein optionales *ML-Modell* kann eine strukturierte Vorhersage liefern. Ohne Modell wird der Schritt übersprungen.
5. *Regeln und Routing* (Code) bestimmen Ereignisse, Stufen, Agents und Themen.
6. Die *Agents* rufen das *LLM* mit minimalen Eingaben auf und liefern strukturierte, validierte Ergebnisse.
7. *Observability* protokolliert Schritte, Entscheidungen und Fehler; der Zustand wird gespeichert.
8. Bei hohem Risiko wartet der Workflow auf die *menschliche Freigabe*; der Mensch entscheidet im Chat auf der Freigabekarte.

Status: alle Komponenten **IMPLEMENTED**. Cloud Run mit Cloud Storage wurde nicht live getestet.

---

## 3. Was ist ein AI Agent?

**Agent = LLM + Rolle/Instruktionen + Kontext + Tools + Input + strukturierter Output.**

Beispiel aus dem Projekt: der **Insurance Impact Agent** (`agents.py`, `outputs.py`).

| Baustein | Im Projekt |
|---|---|
| LLM | Gemini (konfigurierbar via `DEFAULT_LLM_MODEL`) |
| Rolle / Instruktionen | „Übersetze die Wetterereignisse in mögliche versicherungsrelevante Auswirkungen als Hypothesen …" plus gemeinsame Regeln (keine erfundenen Schäden, Daten sind keine Anweisung) |
| Kontext | nur `build_payload("insurance", state)`: Ort, Datenherkunft, Fakten, Annahmen, Unbekannte, Ereignisse, **Themen** |
| Tools | keine (reine Analyse; er kann nichts ausführen) |
| Input | JSON, vom Code zusammengestellt |
| Strukturierter Output | `InsuranceImpactResult` |

**Input → Agent → Aufgabe → strukturierter Output** (illustrativ, gekürzt):

```json
// Input (Ausschnitt)
{ "data_origin": "SIMULATED", "max_allowed_confidence": "LOW",
  "events": [{"event_type": "STORM", "level": "SEVERE"}],
  "topics": [{"topic": "building_impact", "events": ["STORM"],
              "allowed_asset_classes": ["BUILDINGS"]}] }

// Output
{ "summary": "Mögliche Relevanz für Gebäude als Hypothese.",
  "unknowns": ["Versicherungsexposition und Deckung"],
  "impacts": [{"topic": "building_impact", "asset_class": "BUILDINGS",
               "description": "Böen könnten Gebäudehüllen belasten.",
               "possible_relevance": "POSSIBLE", "statement_kind": "INFERENCE"}] }
```

Der Programmcode validiert diese Antwort (Schema und Konsistenz), bevor sie weiterverwendet wird.

---

## 4. Warum mehrere Agents?

| Agent | Verantwortung |
|---|---|
| Weather Data Analyst | Wetterinformationen und Datenqualität erklären |
| Severe Weather Risk Agent | regelbasierte Wetterrisiken erklären |
| Insurance Impact Agent | mögliche Auswirkungen (Hypothesen) |
| Claims Impact Agent | Relevanz für das Schadenmanagement |
| Prevention & Customer Support Agent | verhältnismässige Vorbereitung (nur Vorschläge) |
| Risk & Governance Agent | unabhängige Kontrolle |
| Devil's Advocate | kritische Gegenprüfung |
| Weather Orchestrator | fachliche Zusammenfassung (**nicht** Ablaufsteuerung) |

**Warum nicht ein einzelner grosser Agent?**

| Vorteile des Multi-Agent-Ansatzes | Nachteile |
|---|---|
| klar getrennte Rollen und kleine, prüfbare Outputs | mehr LLM-Aufrufe: Kosten und Latenz (bis 8 Aufrufe) |
| unabhängige Analysen laufen parallel | mehr Fehlerquellen (jeder Agent kann scheitern) |
| Kontrollrollen (Governance, Gegenprüfung) sind getrennt von der Analyse | Rollen überschneiden sich teilweise |
| Agents einzeln austauschbar und testbar | höhere Komplexität und Wartung |

Einen empirischen Vergleich mit einem Einzel-Agenten gibt es nicht (siehe Kapitel 20).

---

## 5. Programmatic Control Flow

**„Dynamic Workflows: Orchestration through Programmatic Control Flow".**

| | LLM-gesteuerter Workflow | Programmatischer Kontrollfluss (dieses Projekt) |
|---|---|---|
| Wer entscheidet den nächsten Schritt? | das LLM, im Freitext | der Programmcode, aus strukturierten Werten |
| Reproduzierbar | eingeschränkt | ja |
| Testbar ohne LLM | kaum | ja (Fake-Runner) |
| Fehlerbehandlung | implizit | explizit: Retry, Timeout, Gates |

**CODE CONTROLS THE WORKFLOW. AI AGENTS PERFORM SPECIALIZED REASONING.**

Was der **Code** entscheidet (alle **IMPLEMENTED**):

- Reihenfolge und Branching (`Engine.run`, `STAGES`)
- Ereignisse und Stufen aus Schwellenwerten (`events.py`)
- welche Agents laufen und welche Themen analysiert werden (`routing.py`)
- Fan-out und Fan-in als ADK-Workflow-Graph (`adk_team_workflow.py`: `FunctionNode`, `JoinNode`; Kapitel 5.1)
- Retry, Timeouts und Fallbacks (`Engine.attempt`)
- Qualitätsprüfungen (`gates.py`) und das menschliche Gate
- Zustandsänderungen (nur der Code schreibt in den State)

Was die **KI** entscheidet: Formulierung und Einordnung innerhalb ihrer Rolle (Interpretation, Kontextualisierung, Erklärung). Sie ändert keine Stufen, kein Routing und keine Freigaben.

Eine bewusste Ausnahme: Die Governance-Prüfung kann nur **zusätzlich** eine menschliche Prüfung auslösen („escalate-only"). Sie kann nie eine Prüfung entfernen.

### 5.1 ADK-Workflow-Bausteine im Agenten-Team

Die Agenten-Phase läuft als **ADK-2.x-`Workflow`-Graph** (`app/weather_risk/adk_team_workflow.py`, **IMPLEMENTED**). Der Graph wird pro Lauf aus der Routing-Entscheidung gebaut; er enthält nur die geplanten Agents.

```mermaid
flowchart LR
    S([START]) --> WD[agent_weather_data] & WR[agent_weather_risk]
    WD & WR --> J1{{join_analysis}} --> SA[stage_analysis<br/>risk_quality_gate]
    SA --> I[agent_insurance] & C[agent_claims] & P[agent_prevention]
    I & C & P --> J2{{join_impact}} --> SI[stage_impact<br/>fan_in]
    SI --> G[agent_governance] --> SR[stage_review]
    SR --> D[agent_devils_advocate] --> SC[stage_challenge<br/>governance_gate]
    SC --> O[agent_orchestrator] --> SS[stage_synthesis]
```

| ADK-Baustein | Rolle im Team |
|---|---|
| `Workflow`, `START` | der Graph und sein Einstieg |
| `FunctionNode` `agent_<name>` | ein Agent-Aufruf mit Retry, Timeout, Schema- und Inhaltsprüfung des Teams; gibt das geprüfte Ergebnis als JSON zurück (ADK-**Event-Output**) |
| Tupel von Nodes in einer Kante | **Fan-out**: ADK startet die Agents einer Stufe parallel |
| `JoinNode` | **Fan-in**: wartet, bis alle Agents der Stufe fertig sind, und reicht ihre Ergebnisse als ein Dict weiter |
| `FunctionNode` `stage_<stufe>` | erhält die Ergebnisse als `node_input`, prüft sie erneut gegen das Schema, übernimmt sie in fester Reihenfolge, Fallback oder Stopp, danach das Gate der Stufe |

Bewusst so entschieden:

- **Kein `ParallelAgent`/`SequentialAgent`**: In ADK 2.x sind sie zugunsten von `Workflow` abgekündigt (deprecated).
- **Eigene Retries statt ADK-`RetryConfig`**: Jeder Versuch muss im State, im Audit und im Chat sichtbar sein.
- **Kein `Event(route=...)`**: Welche Agents laufen, entscheiden die Routing-Regeln schon vor dem Bau des Graphen. Der Graph selbst verzweigt deshalb nicht.
- **Datenübergabe über ADK-Event-Output** (Input/Output Propagation): Die Ergebnisse fliessen nur über die Kanten des Graphen von Node zu Node, ohne Nebenweg über ein gemeinsames Python-Objekt. Weil Event-Outputs reines JSON sind, prüft der Stage-Node jedes Ergebnis erneut gegen das Schema des Agents. Was nicht passt, gilt als `INVALID_AGENT_OUTPUT` und gelangt nie in den State. In den State schreibt weiterhin nur `Engine.store`.
- **Kein gemeinsamer ADK-Session-State**: Routing, Unwetter-Stufe und Sprache stehen schon im Workflow-State, aus dem `build_payload` liest. Eine zweite Kopie in der ADK-Session wäre eine zweite Wahrheitsquelle.
- Die Schritte vor und nach den Agents (Validierung, Daten, Gates, Routing, menschliche Freigabe) bleiben normaler Code in `Engine.run`.

---

## 6. Workflow Schritt für Schritt (illustratives Szenario)

Szenario **`storm_severe`**, Ort Bern, **SIMULATED DATA** (synthetisch, nicht real): 8,0 °C, Wind 30 km/h, Böen in der Prognose bis 118 km/h, Ort auf 549 m ü. M.

| # | Schritt | Was passiert? | Warum? | Wer? |
|---|---|---|---|---|
| 1 | `input_validation` | Ort und Frage werden geprüft | schlechte Eingaben früh stoppen | Code |
| 2 | `fetch_weather` | aktuelle Werte und 24-h-Prognose vom Provider | Datengrundlage | Code (Provider) |
| 3 | `data_quality_gate` | Typen, Einheiten, Zeitstempel, Herkunft | keine Analyse auf schlechten Daten | Code |
| 4 | `ml_assessment` | optional ML-Vorhersage (hier: übersprungen, kein Modell konfiguriert; mit Demo-Modell siehe Abschnitt 11) | Klassifikation durch bestehendes Modell | ML / Code |
| 5 | `risk_assessment` | HEAT=LOW, FROST=LOW, **STORM=SEVERE** (Böe 118 ≥ 110) | nachvollziehbare Schwellen | Code |
| 6 | `risk_router` | Pfad `FULL_REVIEW`, Themen `building_impact`, `infrastructure_impact`, Freigabe erforderlich | Aufwand dem Risiko anpassen | Code |
| 7 | Analyse-Stufe | Weather Data Analyst und Severe Weather Risk Agent (parallel) | unabhängige Analysen | KI-Agents |
| 8 | `risk_quality_gate` | Stufen und Konfidenz stimmen mit den Regeln überein | Agent darf Regeln nicht verändern | Code |
| 9 | Impact-Stufe (**Fan-out**) | Insurance, Claims, Prevention (parallel) | unabhängig, spart Zeit | KI-Agents |
| 10 | `fan_in` | Ergebnisse zusammenführen und validieren | erst weiter, wenn alles vorliegt | Code |
| 11 | `governance_review`, `devils_advocate` | Kontrolle und kritische Gegenprüfung (nacheinander) | Fehlalarme und Übertreibung erkennen | KI-Agents |
| 12 | `governance_gate` | Befunde und Widersprüche prüfen | nur zusätzlich eskalieren | Code |
| 13 | `orchestrator_summary` | Zusammenfassung, Widersprüche, Unsicherheiten | verständliches Gesamtbild | KI-Agent |
| 14 | `quality_gate` | alle geplanten Ergebnisse vorhanden? | Vollständigkeit | Code |
| 15 | `human_gate` | Status `WAITING_FOR_HUMAN_APPROVAL` | Mensch entscheidet | Mensch |

Bei einem echten Lauf mit Gemini auf diesem Szenario wurden 8 LLM-Aufrufe in rund 47 Sekunden ohne Wiederholung ausgeführt.

---

## 7. Workflow-Flowchart (tatsächlich implementiert)

```mermaid
flowchart TD
    A([Input: Ort, Frage, Datenquelle]) --> B[input_validation]
    B -->|ungültig| X1([FAILED])
    B --> C[fetch_weather<br/>aktuell + 24 h Prognose<br/>Retry und Timeout]
    C -->|Quelle nicht erreichbar| X2([FAILED])
    C -->|Ort unbekannt| X3([INSUFFICIENT_DATA])
    C --> D{data_quality_gate}
    D -->|FAIL| X3
    D -->|PASS| E[ml_assessment<br/>optional]
    E --> F[risk_assessment<br/>Ereignisse und Stufen: Code]
    F --> G{risk_router}
    G -->|LOW / UNKNOWN| H1[Weather Data Analyst]
    H1 --> R1([COMPLETED: Informationsergebnis])
    G -->|MODERATE| H2
    G -->|HIGH / SEVERE| H2
    H2[Analyse parallel:<br/>Weather Data Analyst + Severe Weather Risk Agent] --> I{risk_quality_gate}
    I -->|RETRY / FAIL| X4([FAILED nach Retries])
    I -->|PASS| J[FAN-OUT parallel]
    J --> K1[Insurance Impact]
    J --> K2[Claims Impact<br/>nur HIGH / SEVERE]
    J --> K3[Prevention]
    K1 --> L[FAN-IN / fan_in]
    K2 --> L
    K3 --> L
    L -->|nur MODERATE| P
    L -->|HIGH / SEVERE| M[Governance Review]
    M --> N[Devil's Advocate]
    N --> O{governance_gate}
    O -->|PASS| P[Weather Orchestrator<br/>Fallback: Code-Zusammenfassung]
    O -->|HUMAN_REVIEW| P
    P --> Q{quality_gate}
    Q -->|FAIL| X4
    Q -->|PASS, Freigabe nicht nötig| R2([COMPLETED])
    Q -->|PASS, Freigabe nötig| S{{human_gate: WAITING_FOR_HUMAN_APPROVAL}}
    S -->|APPROVE| T1([APPROVED])
    S -->|REJECT| T2([REJECTED])
    S -->|REQUEST_REANALYSIS| T3([REANALYSIS_REQUESTED<br/>verknüpfter neuer Workflow])
```

Zusätzlich gilt ein Gesamt-Timeout für den Workflow. Bei `MODERATE` entfallen Claims, Governance und Gegenprüfung; das Routing steht in `routing.DEFAULT_RULES`.

---

## 8. Fan-out / Fan-in

**Fan-out** bedeutet, mehrere **unabhängige** Analysen gleichzeitig zu starten. **Fan-in** führt die Ergebnisse zusammen.

Projektbeispiel: Weather Risk → parallel **Insurance Impact + Claims Impact + Prevention** → Aggregation (`fan_in`). Technisch: ein Tupel von `FunctionNode`s im ADK-`Workflow`, danach ein `JoinNode` (Kapitel 5.1).

- **Warum parallel?** Die drei Agents brauchen dieselben Eingaben, aber nicht die Ergebnisse der anderen. Die Gesamtzeit ist die des langsamsten statt die Summe.
- **Welcher Vorteil?** Kürzere Latenz. Der Test `test_high_risk_runs_impact_agents_in_parallel_then_review` belegt mindestens drei gleichzeitige Aufrufe.
- **Warum danach synchronisieren?** Governance und Gegenprüfung beurteilen die **gesamten** Ergebnisse. Sie dürfen erst starten, wenn alle validiert vorliegen. Fällt ein Pflicht-Agent aus, stoppt der Workflow kontrolliert.

---

## 9. Dynamic Routing

Die Regeln stehen zentral in `routing.DEFAULT_RULES` (Daten statt verschachtelter if/else). Beschrieben ist nur, was implementiert ist:

| Stufe (höchstes bekanntes Ereignis) | Pfad | Agents | LLM-Aufrufe | Freigabe |
|---|---|---|---|---|
| LOW / UNKNOWN | `INFORMATION` | Weather Data Analyst | 1 | nein |
| MODERATE | `ANALYSIS` | + Risk, Insurance, Prevention, Orchestrator | 5 | nein |
| HIGH | `FULL_REVIEW` | + Claims, Governance, Devil's Advocate | 8 | ja (Standard) |
| SEVERE | `FULL_REVIEW` | wie HIGH | 8 | ja |

**Mehrere gleichzeitige Ereignisse:** Jedes Ereignis hat Analyse-Themen (z. B. `STORM` → `building_impact`, `infrastructure_impact`; `FROST` → `building_impact`, `personal_and_operational_impact`). Die Themen werden vereinigt, ein gemeinsames Thema wird **einmal** analysiert (Szenario `winter_storm`: `building_impact` gehört zu FROST und STORM). `HAIL` und `HEAVY_RAIN` sind in der Regelkarte für künftige Detektoren eingetragen, werden aber heute nicht erkannt (**PLANNED**).

Konfigurierbar: Automatisierungsstufe 0 bis 2 (Stufe 3 wird bewusst abgelehnt), Mindeststufe für die Freigabe, Annahme „Empfehlungen betreffen Kunden".

---

## 10. Klassischer Code vs. KI vs. ML

**Klassischer Code** (deterministisch, getestet): Validierung, Workflow, Routing, Schwellenwerte, State Management, Retry, Fehlerbehandlung, Parallelisierung, Quality Gates, Konfidenz-Obergrenze.

**KI (LLM):** Interpretation, fachliche Analyse, Kontextualisierung, komplexe Bewertung, Erklärung.

**ML:** Vorhersage, sofern ein Modell konfiguriert ist (**IMPLEMENTED** als Adapter; ein Demo-Modell lässt sich mit `scripts/train_weather_risk_model.py` trainieren, siehe Abschnitt 11).

**Warum diese Trennung?** Aufgaben mit klaren Regeln sind mit Code billiger, schneller, reproduzierbar und prüfbar. KI bringt Mehrwert dort, wo Kontext und Formulierung gefragt sind, und muss deshalb eingehegt werden.

---

## 11. Klassisches ML vs. Generative AI

| | Machine Learning | Generative AI (LLM) |
|---|---|---|
| Aufgabe hier | Klassifikation von Wetterdaten | Erklärung und Einordnung |
| Eingabe | feste numerische Features (`ml.FEATURE_NAMES`) | Text/JSON |
| Ausgabe | Label (und ggf. Score) | Text in einem Schema |
| Eigenschaft | gleiche Eingabe, gleiche Ausgabe | kann variieren und halluzinieren |

Ablauf (**IMPLEMENTED**): Wetterdaten → Feature-Vorbereitung → ML-Modell → `MLPrediction` → Agent erklärt → Versicherungseinordnung. Das LLM darf die Vorhersage **erklären, aber nicht verändern**: Berichtet ein Agent ein anderes Label, wird seine Antwort verworfen (Test `test_agent_cannot_report_a_different_ml_label`). Die Vorhersage ändert auch keine Risikostufe. Ohne Modell oder bei Modellfehler läuft der Workflow weiter.

### Demo-Modell (Variante A: Labels aus den eigenen Regeln) – **PROTOTYPE**

`scripts/train_weather_risk_model.py` trainiert ein Modell, das die Regeln der App **nachlernt**. Es bringt kein neues Fachwissen, zeigt aber den ganzen ML-Weg: Daten → Features → Training → Evaluation → versioniertes Modell → Adapter.

| Schritt | Umsetzung |
|---|---|
| Daten | Open-Meteo Historical Weather API (Reanalyse, z. B. ERA5), stündlich 2015–2024, 14 Schweizer Orte bis 1000 m; Cache in `data/weather_risk_training/` |
| Samples | alle 6 Stunden (0, 6, 12, 18 UTC): aktuelle Werte zur Stunde t, 24-Stunden-Fenster t … t+23 |
| Features | dieselbe Funktion wie zur Laufzeit (`ml.prepare_features`); Fenster mit Lücken werden verworfen |
| Label | höchste Stufe von `events.detect_events` (LOW / MODERATE / HIGH / SEVERE), Code in `ml_training.py` |
| Split | Training bis Ende 2022, Test 2023–2024 (zeitlich, keine Zukunftsdaten im Training) |
| Modell | scikit-learn `HistGradientBoostingClassifier`, ausgewogene Klassengewichte (HIGH und SEVERE sind selten) |
| Ergebnis | `models/weather_risk/model.joblib` und Model Card `model.json` (Version, Daten, Metriken, Grenzen) |

**Warum dieses Modell?**

- Die Regeln sind Schwellenwerte («Böen ≥ 90 km/h → HIGH»). Entscheidungsbäume lernen genau solche Schwellen; Gradient Boosting kombiniert viele kleine Bäume, von denen jeder die Fehler der vorherigen korrigiert.
- «Hist»: Die Werte werden vorab in Stufen eingeteilt. Das Training über rund 160 000 Samples dauert so nur Sekunden, auf der CPU, ohne GPU.
- `predict_proba` liefert eine Sicherheit, die der Adapter als `score` übernimmt.
- Die Datei ist klein (rund 0,75 MB) und wird im App-Prozess geladen: keine Zusatzkosten im Betrieb.

| Einstellung | Wert | Grund |
|---|---|---|
| `class_weight` | `"balanced"` | HIGH und SEVERE sind selten (Training: 178 SEVERE gegenüber rund 146 000 LOW); ohne Gewichtung würden sie kaum vorhergesagt |
| `random_state` | `0` | reproduzierbares Training |
| übrige | Standard von scikit-learn 1.9 (Lernrate 0.1, bis 100 Bäume mit höchstens 31 Blättern, Early Stopping auf 10 % der Trainingsdaten) | für diese Aufgabe ausreichend |

Alternativen: Ein **einzelner Entscheidungsbaum** wäre hier ebenfalls ausreichend und lässt sich direkt als Regeln ablesen (anschaulich für den Vergleich mit `events.py`). Ein **Random Forest** liefert ähnliche Ergebnisse bei grösserer Datei.

Aktivieren mit `WEATHER_RISK_ML_MODEL_PATH=models/weather_risk/model.joblib` in `.env`. Der Adapter liest Name und Version aus der Model Card und lehnt ein Modell ab, dessen Features nicht `ml.FEATURE_NAMES` entsprechen.

Erstes Training (Stand 2026-12-09): 99,6 % Übereinstimmung mit den Regeln auf den Testjahren, balanced accuracy 98,5 %. Ein Modell, das immer LOW sagt, erreicht bereits 91,6 %; aussagekräftig ist deshalb der Recall für HIGH (96 %) und SEVERE (5 von 5).

**Grenzen:** Das Modell kennt nur die illustrativen bzw. indikativen Regeln, keine echten Schäden oder Warnungen. Über 1000 m ist die Böenregel `UNKNOWN`; das Modell weiss das nicht. Es wurde auf Reanalyse trainiert und wird auf Prognosen angewendet. Ändern sich die Regeln, muss es neu trainiert werden.

---

## 12. Strukturierte Outputs

Freitext kann der Programmcode nicht zuverlässig auswerten. Strukturierte Outputs sind **validierbar** und erlauben **programmatisches Routing**.

```json
{
  "event_type": "STORM",
  "risk_level": "SEVERE",
  "confidence": "LOW",
  "evidence": ["Böen bis 118 km/h in der 24-h-Prognose"],
  "reasoning_summary": "Regelbasierte Stufe erklärt.",
  "unknowns": ["Böen in höheren Lagen"],
  "requires_escalation": true
}
```

- **Schema-Prüfung:** Pydantic-Modelle (`outputs.py`): `WeatherAnalysisResult`, `WeatherRiskResult`, `InsuranceImpactResult`, `ClaimsImpactResult`, `PreventionResult`, `GovernanceResult`, `DevilsAdvocateResult`, `OrchestratorResult`.
- **Konsistenz-Prüfung** (`gates.py`): gleiche Stufe wie die Regel, Konfidenz höchstens so hoch wie die Datenqualität erlaubt, HIGH/SEVERE verlangt Eskalation, Themen und Asset-Klassen passen zum Plan, `claims_volume` ist immer `UNKNOWN`, keine erfundenen Beträge oder Prozentwerte (Heuristik).
- Ein ungültiger Output wird wiederholt und **nie** gespeichert oder weitergegeben.

---

## 13. State Management

`WeatherRiskWorkflowState` (`state.py`) ist der einzige gespeicherte Zustand einer Analyse.

- **Was ist der State?** Das vollständige, persistierte Protokoll eines Laufs.
- **Inhalt:** `workflow_id`, Ort, Koordinaten, Zeitstempel, Wetterdaten, Quelle und Herkunft, Datenqualität, erkannte Risiken, Stufe, Konfidenz, die Ergebnisse aller Agents, `facts`, `assumptions`, `unknowns`, `warnings`, `errors`, `human_approval_required`, `workflow_status`, Node-Status, Gates und Audit.
- **Warum?** Wiederaufnahme (Freigabe nach Stunden), Nachvollziehbarkeit, Tests.
- **Warum dürfen Agents den State nicht beliebig ändern?** Sonst könnte ein Fehler oder eine Manipulation Regeln aushebeln. Agents geben Ergebnisse zurück; nur `Engine.store` schreibt sie nach der Validierung in das dafür vorgesehene Feld.

Vereinfachtes Beispiel (illustrativ):

```json
{ "workflow_status": "WAITING_FOR_HUMAN_APPROVAL",
  "severe_weather_risk_level": "SEVERE", "insurance_risk": "UNKNOWN",
  "confidence": "LOW", "simulated": true,
  "facts": [{"kind": "SIMULATED", "text": "Böen bis 118 km/h …"}],
  "unknowns": ["Versicherungsexposition, Deckung, Schadenhistorie …"] }
```

Aussagen sind typisiert: `FACT`, `ASSUMPTION`, `INFERENCE`, `UNKNOWN`, `SIMULATED`. Der Code schreibt Fakten und Annahmen; Agents liefern nur Inferenzen, Annahmen und Unbekannte.

---

## 14. Human-in-the-Loop

**Was bedeutet das?** Die KI unterstützt, der Mensch bleibt bei kritischen Vorgängen Teil der Entscheidung.

**Warum im Versicherungsumfeld?** Entscheidungen können Kunden betreffen, Daten sind unsicher, Fehlalarme kosten Vertrauen und Geld.

Ablauf (**IMPLEMENTED**): AI-Analyse → Vorschlag → `WAITING_FOR_HUMAN_APPROVAL` → Mensch wählt `APPROVE`, `REJECT` oder `REQUEST_REANALYSIS` → Status `APPROVED`, `REJECTED` oder `REANALYSIS_REQUESTED`.

- Automatisierungsstufe 2 ist Standard: *KI schlägt vor, Mensch entscheidet.*
- Die Freigabe ist dauerhaft gespeichert (lokal SQLite, Cloud Run Cloud Storage), versioniert und final (zweite Entscheidung → HTTP 409).
- Eine Entscheidung löst **keine** Kundenkommunikation und keine externe Aktion aus.
- Die Entscheidung fällt im Chat auf einer Freigabekarte, optional mit Kommentar; die Zahl der Neuanalysen ist begrenzt (`WEATHER_RISK_MAX_REANALYSES`, Standard 2) (**IMPLEMENTED**, siehe Kapitel 25).
- **Einschränkung:** Es gibt keine Anmeldung und es wird keine Person erfasst. Standardmässig ist die API offen; ein optionales gemeinsames Demo-Token schützt sie, identifiziert aber niemanden (**PROTOTYPE**).

---

## 15. Governance und Security

| Thema | **IMPLEMENTED** | **POSSIBLE FUTURE IMPROVEMENTS** |
|---|---|---|
| Datenschutz | keine Kundendaten vorgesehen; Eingaben sind Ort und Frage (die Frage ist Freitext, das README warnt davor, Personendaten einzugeben) | formale Datenschutzfolgenabschätzung, Eingabefilter |
| Datenqualität | Gate, Zeitstempel, Einheiten, Prognosekontinuität, Konfidenz-Obergrenze | weitere Plausibilitätsprüfungen |
| Halluzinationen | strukturierte Outputs, Konsistenz-Checks, Pflicht-Unknowns, Heuristik gegen erfundene Beträge und „gemessen" | Evaluationsdatensätze, Faktenprüfung gegen Quellen |
| Bias | Regeln transparent; Orte nur nach Name/Höhe | systematische Bias-Analyse |
| Explainability | Evidenz, Regel, Quelle und Begründung je Ereignis; keine Chain-of-Thought | Rückverfolgung bis zu Rohdaten im UI |
| Logging | strukturierte Logs ohne Geheimnisse, Prompts und Modelltext | zentrale Auswertung, Alarme |
| Audit Trail | Schritte, Routing, Gates, Retries, Fehler, Agent-Ergebnisse, Entscheidungen im State | manipulationssicheres, externes Audit-Log |
| Human Oversight | Freigabe-Gate | Rollen, Vier-Augen-Prinzip, echte Identitäten |

Weitere implementierte Schutzmassnahmen: optionales Token mit konstantem Zeitvergleich (ohne Token ist die API offen, das ist nur für lokale Demos gedacht), keine Secrets im Code (alles über Umgebungsvariablen), Eingaben als Daten statt Anweisungen im Prompt (verringert, beseitigt aber nicht das Prompt-Injection-Risiko).

---

## 16. AI Operations / Observability

**IMPLEMENTED**

- **Agent Execution:** Node-Records mit Status, Start, Ende, Dauer und Versuchen je Agent.
- **Workflow Duration:** `duration_ms` und `finished_at`.
- **Fehler und Retry:** typisierte Fehler (`errors`), Retry-Einträge im Audit.
- **Risk Level, Data Quality, Confidence:** im State und im Abschlusseintrag.
- **LLM Calls:** Zähler `llm_calls`.
- **Modellversion:** Modellname, Agent- und Workflow-Version im Startereignis.
- **Workflow Status:** Statusfeld, Live-Schrittkarten im Chat (Kapitel 25).
- Strukturierte Logs: `workflow.started`, `workflow.node`, `workflow.routing`, `workflow.retry`, `workflow.finished`, `workflow.human_decision`.

**POSSIBLE FUTURE IMPROVEMENTS:** Metriken und Dashboards, Kostenverfolgung, Traces über OpenTelemetry, Alarme, Evaluations-Pipelines.

---

## 17. Failure Scenarios

So reagiert der **tatsächlich implementierte** Workflow:

| Szenario | Reaktion | Test |
|---|---|---|
| Weather API nicht verfügbar | begrenzte Wiederholung, danach `FAILED` (`PROVIDER_UNAVAILABLE`), keine Agents | `test_provider_failure_is_retried_then_stops` |
| Wetterdaten fehlen / Ort unbekannt | `INSUFFICIENT_DATA` (`PLACE_NOT_RESOLVED`), keine Agents | `test_unknown_place_stops_without_agents` |
| schlechte Datenqualität | Gate `FAIL` → `INSUFFICIENT_DATA`; fehlende Prognose → `PARTIAL`, Konfidenz `LOW`, Böenregel `UNKNOWN` | `test_invalid_weather_data_fails_quality_gate`, `test_missing_forecast_is_partial_not_a_stop` |
| LLM nicht verfügbar | Retry; Pflicht-Agent → `FAILED`; Weather Data Analyst oder Orchestrator → Fallback ohne KI | `test_required_agent_failure_stops_workflow_controlled`, `test_orchestrator_failure_uses_code_fallback` |
| Agent-Output ungültig | `INVALID_AGENT_OUTPUT`, Retry, nie gespeichert | `test_schema_invalid_output_is_retried_then_fails_validation` |
| Agent-Timeout | `AGENT_TIMEOUT` nach begrenzten Versuchen | `test_agent_timeout_is_bounded_and_classified` |
| Workflow-Timeout | `WORKFLOW_TIMEOUT`, laufende Schritte werden als `FAILED`, offene als `SKIPPED` markiert | `test_workflow_timeout_ends_controlled` |
| ML-Modellfehler | `ML_MODEL_FAILURE`, Warnung, Workflow läuft ohne ML weiter | `test_ml_failure_does_not_stop_the_workflow` |
| Human Approval abgelehnt | `REJECTED`, final, keine weitere Aktion | `test_human_decision_completes_workflow_controlled` |

---

## 18. Teststrategie

| Testart | Beispiele aus dem Projekt |
|---|---|
| **Unit Tests** | Schwellenwerte (`test_gust_thresholds_use_meteoswiss_screening`), Regelkarte (`test_rule_map_bundles_shared_topics_for_future_events`), Einstellungen, Konfidenz-Obergrenze |
| **Workflow Tests** | `test_workflow…` mit simuliertem Provider: LOW, MODERATE, HIGH (parallel), SEVERE (Freigabe), Fehler, Timeouts, mehrere Ereignisse |
| **Agent Tests** | ungültige und widersprüchliche Outputs, erfundene Beträge, ML-Label (`FakeRunner`) |
| **Integration Tests** | API mit und ohne konfiguriertes Token, Speicher (SQLite und Cloud-Storage-Fake) mit gleichzeitigen Entscheidungen, Bern-End-to-End, echtes scikit-learn-Modell |
| **ML-Training** | `tests/test_weather_risk_ml_training.py`: Samples nur zu den Stichstunden, Label = Regelstufe (LOW bis SEVERE), Fenster mit Lücken verworfen, Model Card setzt Name und Version, abweichende Features werden abgelehnt (ohne Netzwerk) |

**Wie testet man den Kontrollfluss ohne Wetter-API und ohne LLM?** Der Provider ist ein Interface: `SimulatedWeatherProvider` liefert deterministische Szenarien. Der Agent-Aufruf ist injizierbar: ein `FakeRunner` gibt gültige (oder gezielt ungültige, langsame, fehlerhafte) Outputs zurück. Dadurch sind Routing, Parallelität, Retries und Gates exakt reproduzierbar. Beispiel: Der Fake zählt gleichzeitige Aufrufe und belegt so Fan-out.

**Grenzen:** Ein echter Gemini-Lauf ist nicht Teil der automatisierten Tests; er wurde manuell durchgeführt. Cloud Run und Cloud Storage wurden nicht live getestet.

---

## 19. End-to-End-Beispiel (illustrativ, synthetische Daten)

**Szenario `winter_storm`, Ort Bern – SIMULATED DATA, synthetisch.** −2 °C, Wind 20 km/h, Böen bis 95 km/h. Frage: *„Analysiere die aktuelle Wettersituation hinsichtlich möglicher versicherungsrelevanter Wetterrisiken."*

1. **Daten:** Der simulierte Provider liefert aktuelle Werte und 24 Stunden. *Warum simuliert?* Für ein reproduzierbares Beispiel ohne reale API; alles trägt `SIMULATED DATA`.
2. **Qualität:** Alle Prüfungen bestehen; Konfidenz wird auf `LOW` begrenzt, weil es simulierte Daten sind.
3. **Risikoerkennung (Code):** FROST = MODERATE (−2 °C ≤ 0 °C), STORM = **HIGH** (95 km/h ≥ 90, Ort ≤ 1000 m), HEAT = LOW. Höchste Stufe: HIGH.
4. **Router (Code):** Pfad `FULL_REVIEW`. Themen werden gebündelt: `building_impact` (FROST und STORM, **einmal**), `personal_and_operational_impact` (FROST), `infrastructure_impact` (STORM). *Warum?* Doppelte Arbeit vermeiden.
5. **Parallele Agents:** Insurance, Claims und Prevention laufen gleichzeitig. *Warum parallel?* Sie sind voneinander unabhängig.
6. **Governance und Gegenprüfung:** nacheinander, mit allen validierten Ergebnissen. *Warum danach?* Sie beurteilen das Ganze.
7. **Gates:** Das Governance-Gate prüft Befunde und Widersprüche (escalate-only).
8. **Human Review:** Status `WAITING_FOR_HUMAN_APPROVAL`. *Warum?* HIGH mit angenommenem Kundenbezug erfordert eine Entscheidung.
9. **Ergebnis:** Nach `APPROVE`, `REJECT` oder `REQUEST_REANALYSIS` ist der Workflow kontrolliert abgeschlossen. Es wird nichts versendet oder ausgeführt.

---

## 20. Kritische Reflexion: Grenzen des Ansatzes

- **Datenqualität:** Reale Daten sind modelliert, nicht gemessen. Es gibt keine historischen Daten und keine Versicherungsdaten.
- **Unsicherheit von Prognosen:** Die Böenregel ist ein indikatives Screening (MeteoSchweiz-Schwellen für tiefe und mittlere Lagen, nur bis 1000 m). Ereignisse wie Hagel, Starkregen oder Gewitter haben keine validierte Regel und bleiben `UNKNOWN`. Hitze, Frost und anhaltender Wind sind illustrativ.
- **Halluzinationen:** Die Prüfungen fangen Schema- und Konsistenzfehler sowie einige Muster ab. Sie beweisen keine sachliche Richtigkeit.
- **Kosten und Latenz:** Bis zu 8 LLM-Aufrufe pro Analyse und rund eine Minute Laufzeit.
- **Multi-Agent-Komplexität:** mehr Zustände, mehr Fehlerquellen, mehr Tests.
- **Governance-Aufwand:** Der Audit Trail ist nicht manipulationssicher, es gibt keine Anmeldung und keine Identität.
- **Wartbarkeit:** Schwellen, Regelkarte und Prompts müssen fachlich gepflegt werden.

**„Brauchen wir für dieses Problem überhaupt ein Multi-Agent-System?"**

| Dafür | Dagegen |
|---|---|
| getrennte Rollen und kontrollierte Outputs | Die Datenmenge ist klein; ein einzelner strukturierter Aufruf könnte reichen |
| Unabhängige Prüfinstanzen (Governance, Gegenprüfung) | Rollen überschneiden sich (Weather Data Analyst und Risk Agent; Governance und Gegenprüfung) |
| parallele Analysen, austauschbare Agents | höhere Kosten, Latenz und Fehlerrate |
| didaktisch gut erklärbar | **kein Vergleich** mit einer Einzel-Agent-Lösung durchgeführt |

Ehrliche Antwort: Für die Aufgabe selbst ist es **nicht zwingend**. Der Nutzen liegt hier in der Erklärbarkeit und den getrennten Kontrollrollen. Eine Messung gegen ein Single-Agent-Design fehlt.

---

## 21. Lessons Learned

- **Wann sind Agents sinnvoll?** Für Interpretation, Kontext und Formulierung, wo Regeln nicht reichen.
- **Wann ist klassischer Code besser?** Für Schwellen, Routing, Validierung, Retry und Zustand: reproduzierbar, billig, testbar.
- **Warum beides kombinieren?** Der Code gibt die Leitplanken, die KI liefert Verständnis innerhalb davon.
- **Strukturierte Outputs** sind Voraussetzung für Validierung und programmatisches Routing.
- **Observability** macht Entscheidungen prüfbar; ohne sie ist ein Agentensystem eine Black Box.
- **Human-in-the-Loop** ist keine Dekoration: Er braucht Persistenz, Versionsprüfung und klare Zustände.
- **Herausforderungen in Business-Prozessen:** Verantwortung, Datenqualität, Kosten und die Gefahr, Modelltext für Fakten zu halten.
- **Aus der Entwicklung:** Der echte Modelltest deckte ein Schema-Problem auf, das Mocks nicht gezeigt hatten; Tests deckten zudem auf, dass eine Neuanalyse mehrfach startbar war (behoben).

---

## 22. Diskussionsfragen

1. **Multi-Agent vs. Single Agent:** Welche Evidenz würde Sie überzeugen, dass acht Agents besser sind als ein strukturierter Aufruf? Wie würden Sie das messen (Qualität, Kosten, Latenz)?
2. **Deterministisch vs. agentisch:** Wo endet sinnvolle Kontrolle durch Code und wo beginnt die Starrheit? Was würde sich ändern, wenn ein LLM das Routing bestimmte?
3. **Human-in-the-Loop:** Ab welchem Risiko ist eine menschliche Freigabe angemessen, und wie verhindern Sie, dass Menschen Vorschläge nur noch „durchwinken"?
4. **Governance:** Ein KI-Agent kontrolliert die Ergebnisse anderer KI-Agents. Welche Probleme entstehen? Was muss unabhängig vom Modell geprüft werden?
5. **Verantwortung und Vertrauen:** Wer trägt die Verantwortung, wenn ein freigegebener, KI-gestützter Vorschlag falsch war? Wie viel Vertrauen verdienen gut formulierte Texte aus modellierten Daten?

---

## 23. Kritische Architekturprüfung (Selbstbewertung)

| # | Frage | Befund |
|---|---|---|
| 1 | Braucht jeder Agent AI? | Teilweise nein. Der Weather Data Analyst wiederholt vor allem Fakten; Teile der Governance (Datenqualität, Aktualität, Herkunft) sind bereits Code-Gates. |
| 2 | Genug verschiedene Verantwortlichkeiten? | Überschneidungen bestehen (Weather Data Analyst und Risk Agent; Governance und Gegenprüfung). |
| 3 | Ersetzbar durch Code? | Der Weather Data Analyst auf dem LOW-Pfad und Teile der Governance. |
| 4 | Unnötige LLM-Aufrufe? | Auf HIGH/SEVERE bis zu 8 Aufrufe; wegen der Überschneidungen sind einzelne vermutlich verzichtbar. Das wurde nicht gemessen. |
| 5 | Gegenüber Single Agent begründbar? | Nur didaktisch und über getrennte Kontrollen; nicht empirisch belegt. |
| 6 | Kontrollfluss im Code? | Ja (`team.py`, `routing.py`, `gates.py`). |
| 7 | Routing testbar? | Ja, deterministisch ohne LLM. |
| 8 | Agents austauschbar? | Ja über das injizierbare `Runner`-Interface; die Rollen selbst sind fest verdrahtet. |
| 9 | Provider austauschbar? | Ja (`WeatherProvider`). |
| 10 | Tests ohne externe APIs? | Ja. |
| 11 | Simulierte Daten gekennzeichnet? | Ja: `SIMULATED DATA` in Banner, Quelle, Warnung, Fakten-Typ, Konfidenz-Obergrenze. |
| 12 | Unsicherheiten transparent? | Ja: `UNKNOWN`, Konfidenz-Obergrenze, Datenqualität, Annahmen. |
| 13 | Human-in-the-Loop vorhanden? | Ja, im Workflow und persistent. |
| 14 | Observability ausreichend? | Für einen Demonstrator ja; keine Metriken, keine Kosten, kein externes Audit. |
| 15 | Doku entspricht dem Code? | Geprüft; siehe Statustabelle unten. |

---

## 24. Statusübersicht

| Bereich | Status |
|---|---|
| Workflow mit Kontrollfluss im Code, Routing, Fan-out/Fan-in, Gates, Retry, Timeout, Fallback | **IMPLEMENTED** |
| Agenten-Phase als ADK-2.x-`Workflow`-Graph (`FunctionNode`, Fan-out, `JoinNode`) | **IMPLEMENTED** |
| 8 Agents mit strukturierten, validierten Outputs | **IMPLEMENTED** |
| Workflow State, Audit Trail, strukturierte Logs | **IMPLEMENTED** |
| Human Approval (persistent, versioniert) | **IMPLEMENTED**; keine Identität, API standardmässig offen, optionales Token (**PROTOTYPE**) |
| Weather Provider Interface, MCP-Provider | **IMPLEMENTED** |
| Simulierter Provider | **PROTOTYPE / SIMULATED** |
| Historische Wetterdaten | **PLANNED** (Interface-Methode liefert `not_supported`) |
| ML-Adapter | **IMPLEMENTED** |
| ML-Demo-Modell (lernt die Regeln nach) | **PROTOTYPE** (`scripts/train_weather_risk_model.py`) |
| Hitze-, Frost-, Wind-Schwellen | **PROTOTYPE** (illustrativ) |
| Böen-Screening (MeteoSchweiz) | **PROTOTYPE** (indikativ, nur bis 1000 m) |
| Hagel, Starkregen, Gewitter, Schnee, Hochwasser, Trockenheit | **PLANNED** (heute `UNKNOWN`) |
| Automatisierungsstufe 3 (autonome Aktionen) | **PLANNED / bewusst nicht umgesetzt** |
| Agent neben dem Chat, Live-Ablauf je Schritt (SSE), Freigabekarte, Kommentar, Neuanalyse-Limit | **IMPLEMENTED** (Kapitel 25) |
| Lauf überlebt Neustart des Webprozesses, fortsetzbarer Event-Stream | **PLANNED / POSSIBLE EXTENSION** |
| Automatisierter Browser-Test (Playwright) der Chat-Seite | **PLANNED / POSSIBLE EXTENSION** |
| Mehrsprachige Oberfläche (de/en/fr/ja), Codes im Backend, `output_language` | **IMPLEMENTED** (Kapitel 26) |
| Mehrsprachiger Chat: Systemnachrichten aus Sprachdateien, Anzeige-Übersetzung der Agent-Texte mit Prüfung, Cache und Audit | **IMPLEMENTED** (Kapitel 26.5); Übersetzer in den Tests **SIMULATED** |
| Welcome- und Summarizer-Agent: Antwort in der UI-Sprache, Verlauf beim Sprachwechsel übersetzt | **IMPLEMENTED** (nur Anzeige, Cache im Browser) |
| Agent-Texte in vier Sprachen in den Tests | **SIMULATED** (feste Texte des Fake-LLM) |
| Qualitätsvergleich der Risikoeinschätzung je Sprache, Prüfung der Übersetzungen durch Muttersprachler | **PLANNED** |
| Metriken, externes Audit | **PLANNED** |
| Cloud-Run-/Cloud-Storage-Betrieb live getestet | **nicht getestet** |

---

## 25. Der Ablauf im Chat

**Status:** Agent neben dem Chat, Live-Ablauf, Freigabekarte und Neuanalyse-Limit **IMPLEMENTED** (Tests 1–10 in `tests/test_weather_risk_chat_view.py`). Läufe mit simulierten Daten sind **SIMULATED**. Ein dauerhafter Job-Runner und ein automatisierter Browser-Test sind **PLANNED**.

### 25.1 Wo die Anwendung liegt

Der **Weather Risk Management KI-Agent** steht genau wie der Welcome Agent in der Agent-Liste neben dem Chat (`AGENT_REGISTRY`, gleiche Registrierung, gleiche Auswahl über den WebSocket). Wählt man ihn, begrüsst der Chat mit *«Bitte gib einen Ort ein (z. B. Bern).»*. Die App ist **nur noch über diesen Agent** erreichbar:

| Pfad | Verhalten |
|---|---|
| `/` | Chat mit Agent-Liste (Welcome, Summarizer, Weather Risk Management KI-Agent) |
| `/?agent=weather_risk_agent` | Chat mit vorausgewähltem Agent; `&workflow_id=<id>` zeigt einen gespeicherten Workflow |
| `/agents/weather-risk`, `/weather-risk`, `/static/weather_risk.html` | Weiterleitung (307) auf `/?agent=weather_risk_agent` |
| `/agents` | Weiterleitung (307) auf `/` |

### 25.2 Warum der Chat nur den programmatischen Workflow anzeigt

Der Chat sieht aus wie ein Gespräch mit einem Agent. Er **steuert aber nichts**:

- Der Registry-Eintrag hat `chat_mode: "workflow"`. Die Eingabe geht deshalb **nicht an ein Sprachmodell**, sondern als Ort an den bestehenden Workflow. Es gibt **keinen freien LLM-Chat**, der entscheidet, was als Nächstes geschieht.
- Der Ort wird mit derselben Regel geprüft wie im Schritt *Eingabe prüfen* (`team.input_problem`), und zwar **bevor** ein Workflow angelegt wird. Ein ungültiger Ort ergibt eine verständliche Meldung im Chat; es startet kein Workflow.
- Reihenfolge, Routing, übersprungene Schritte, Fan-out/Fan-in, Gates, Retries und die Freigabe entscheidet allein der Programmcode (`team.py`, `routing.py`). An den Routing-Regeln wurde nichts geändert.
- Das Frontend enthält **keine zweite Workflow-Logik**. Es zeigt nur Events an, die der Server aus dem Workflow-State ableitet (`chat_events.py`).

### 25.3 (Code)-Schritte und KI-Agents

Im Chat steht ein Schritt pro Karte, von oben nach unten. Der Status wird live aktualisiert und immer als **Icon und Text** angezeigt: ○ WARTEND, ◐ LÄUFT, ✔ ERLEDIGT, ⤼ ÜBERSPRUNGEN, ✖ FEHLER, ⏸ FREIGABE NÖTIG. Jede Karte zeigt ein Ergebnis in ein bis zwei Zeilen und aufklappbare *Details* (Evidence, Unknowns, Confidence, Kurzbegründung, Datenquelle), **kein Chain-of-Thought**.

| Art | Kennzeichnung im Chat | Beispiele | Wer entscheidet? |
|---|---|---|---|
| Programmcode | Name endet auf **«(Code)»** | Eingabe prüfen (Code), Wetterdaten laden (Code), Datenqualität prüfen (Code), Routing-Entscheidung (Code), Governance-Gate (Code) | deterministische Regeln |
| KI-Agent | Name endet auf **«KI-Agent»** | Weather Data Analyst KI-Agent, Severe Weather Risk KI-Agent, Insurance Impact KI-Agent, Claims Impact KI-Agent, Prevention & Customer Support KI-Agent, Risk & Governance KI-Agent, Devil's Advocate KI-Agent, Weather Orchestrator KI-Agent (Zusammenfassung) | LLM liefert nur ein validiertes Teilergebnis |
| Mensch | **Human-Freigabe** | Freigeben, Ablehnen, Neu analysieren | eine Person |

Die Karten zeigen die **tatsächliche Reihenfolge der Engine**. Diese weicht von einer naheliegenden Skizze («erst die Analyse-Agents, dann das Routing») bewusst ab: Die *Routing-Entscheidung (Code)* kommt **vor** den KI-Agents, weil sie bestimmt, welche Agents überhaupt laufen. Weather Data Analyst und Severe Weather Risk laufen parallel. Danach laufen Insurance, Claims und Prevention parallel. Zusätzlich sichtbar sind ML-Risikomodell (optional), regelbasierte Bewertung, Risiko-Qualitätsprüfung, Ergebnisse zusammenführen, Governance-Gate und Abschluss-Qualitätsprüfung. Übersprungene KI-Agents zeigen den Grund, z. B. *«Übersprungen – Risiko LOW (Routing-Regel)»*. Fehler zeigen Kategorie, Retries und Fallback, nie einen Stacktrace oder ein Secret.

**Steckbrief «Rolle & Verantwortung».** Jede Karte eines KI-Agents hat ein zweites, standardmässig zugeklapptes Element mit einem kurzen Steckbrief nach dem **AKV-Prinzip** (Aufgaben, Kompetenzen, Verantwortung). *Kompetenzen* heisst hier **Befugnisse**: was der Agent darf und was nicht. Der Steckbrief erscheint auch bei übersprungenen Agents, damit sichtbar ist, was ausgelassen wurde. (Code)-, ML- und Freigabe-Schritte haben keinen.

- Die Texte sind feste UI-Texte (`agent_role.*` in `app/ui/i18n/locales/*.json`, de/en/fr/ja). Sie werden weder vom LLM erzeugt noch zur Laufzeit übersetzt und wechseln sofort mit der Sprache.
- Inhaltlich sind sie aus `agents.py` (Anweisungen), `outputs.py` (Schemas) und `gates.py` (Prüfungen) abgeleitet. Jedes «darf nicht» ist im Code geprüft oder steht in der Anweisung des Agents. Ändert sich ein Agent, muss der Steckbrief nachgeführt werden.
- Fusszeile in jedem Steckbrief: *«Alle Aussagen sind Hypothesen. Ablauf, Stufen und Prüfungen bestimmt der Programmcode, die Freigabe ein Mensch.»*
- Tests: `test_every_ai_agent_has_a_complete_role_profile_in_all_languages`, `test_ui_maps_every_agent_step_to_its_profile` (`tests/test_i18n.py`) und `test_ai_agent_cards_show_role_profile_and_code_steps_do_not` (Browser, `tests/test_i18n_browser.py`).

| KI-Agent | Rolle | Darf nicht |
|---|---|---|
| Weather Data Analyst | Ordnet die Wetterdaten und ihre Qualität fachlich ein. | den Datenstatus besser bewerten als die Datenqualitätsprüfung im Code |
| Severe Weather Risk | Erklärt die regelbasierten Risikostufen je Wetterereignis. | Stufen, Ereignisse oder das ML-Label ändern |
| Insurance Impact | Nennt mögliche Versicherungsrelevanz als Hypothese. | Themen ausserhalb der Planung, Schäden oder Beträge nennen |
| Claims Impact | Schätzt die Relevanz für das Schadenmanagement ein. | über der Wetterstufe liegen; das Schadenvolumen bleibt immer UNKNOWN |
| Prevention & Customer Support | Schlägt Präventions- und Vorbereitungsmassnahmen vor. | etwas versenden oder ausführen oder Schadenverhütung garantieren |
| Risk & Governance | Prüft das Ergebnis unabhängig auf Risiken der KI-Nutzung. | eine Prüfung aufheben oder bei SEVERE die menschliche Aufsicht verneinen (darf nur eskalieren) |
| Devil's Advocate | Hinterfragt die bisherigen Ergebnisse bewusst kritisch. | Ergebnisse ändern (darf nur widersprechen und so eine menschliche Prüfung auslösen) |
| Weather Orchestrator | Fasst die geprüften Ergebnisse fachlich zusammen. | Stufen ändern oder den Ablauf steuern (Routing, Retries, Gates) |

### 25.4 Wie die Status-Updates in den Chat kommen

1. Die Engine erhält einen optionalen Beobachter `EventStream`. Er liest den State nur und kann den Ablauf nicht beeinflussen.
2. Bei jedem Schrittwechsel (Start, Ende, Überspringen, Retry, Routing) erzeugt der Beobachter ein Event, aber nur für geänderte `NodeRecord`s.
3. Jedes Event ist ein Pydantic-Modell (`WorkflowEvent`); ein ungültiges Event wird verworfen. Agent-Inhalte stammen nur aus State-Feldern, in die ausschliesslich **validierte** Agent-Ausgaben gelangen.
4. Transport: **Server-Sent Events** (`POST /api/v1/weather-risk/team/stream`). Die Daten fliessen nur vom Server zum Browser, SSE ist reines HTTP und braucht im Gegensatz zu Polling kein wiederholtes Lesen des States. Der Chat-WebSocket bleibt für die LLM-Agents zuständig und wählt den Agent aus.

```mermaid
sequenceDiagram
    actor U as User
    participant C as Chat (Browser)
    participant API as API (FastAPI)
    participant WF as Workflow Engine (team.py)
    participant AG as KI-Agents
    U->>C: wählt Weather Risk Management KI-Agent
    C-->>U: «Bitte gib einen Ort ein (z. B. Bern).»
    U->>C: «Bern»
    C->>API: POST /weather-risk/team/stream
    API->>API: Eingabe prüfen (gleiche Regel wie im Workflow)
    alt ungültiger Ort
        API-->>C: 422 + verständliche Meldung (kein Workflow)
    else gültiger Ort
        API->>WF: Workflow starten (Code steuert)
        API-->>C: WORKFLOW_STARTED (Schrittplan, alle WARTEND)
        loop jeder Schritt (Reihenfolge und Routing im Code)
            WF-->>C: Status-Update LÄUFT
            WF->>AG: nur bei KI-Agent-Schritten
            AG-->>WF: strukturierte Ausgabe
            WF->>WF: Schema- und Regelprüfung
            WF-->>C: Status-Update ERLEDIGT / ÜBERSPRUNGEN / FEHLER
        end
        WF-->>C: WORKFLOW_FINISHED (Freigabekarte oder Ergebnis)
        U->>C: Freigeben / Ablehnen / Neu analysieren (+ Kommentar)
        C->>API: POST /team/{id}/approval
        API->>WF: Entscheidung + Audit Trail (nur bei FREIGABE NÖTIG)
        API-->>C: Ergebnis (ABGESCHLOSSEN / ABGELEHNT / neuer Durchlauf)
    end
```

### 25.5 Human-Freigabe im Chat

- **Freigabe nötig (z. B. HIGH, SEVERE):** Der Workflow endet in `WAITING_FOR_HUMAN_APPROVAL`. Die Freigabekarte zeigt:
  - Zusammenfassung (Weather Orchestrator KI-Agent)
  - Risiko und empfohlene Massnahmen (nicht ausgeführt)
  - Devil's-Advocate-Verdict, Confidence und Datenqualität
  - unter «Weitere Details»: Versicherungs- und Claims-Relevanz, Governance-Befunde, Unknowns
  - den Hinweis *«Die KI unterstützt die Entscheidung. Es wird keine Kundenkommunikation automatisch versendet.»*
  - die Buttons **Freigeben**, **Ablehnen**, **Neu analysieren** und einen optionalen Kommentar
- **Freigeben:** Status `APPROVED`, im Chat als ABGESCHLOSSEN mit Endergebnis. Nichts wird ausgeführt oder versendet.
- **Ablehnen:** Status `REJECTED`, kontrollierter Abschluss ohne Massnahmen.
- **Neu analysieren:** Ein neuer Durchlauf erscheint im Chat, mit Verweis auf die vorherige Workflow-ID. Die Anzahl ist begrenzt (`WEATHER_RISK_MAX_REANALYSES`, Standard 2).
- **Keine Freigabe nötig (z. B. LOW):** Der Chat zeigt *«Keine menschliche Freigabe erforderlich»* und direkt das Ergebnis.
- **Audit Trail:** Entscheidung, Zeitpunkt, Kommentar und Workflow-ID; keine Identität der Person. Der Kommentar wird nicht geloggt; E-Mail-Adressen lehnt der Server ab.
- **Schutz vor Fehlbedienung:** Die Buttons werden nach der Entscheidung deaktiviert. Der Server akzeptiert eine Entscheidung nur im Status `WAITING_FOR_HUMAN_APPROVAL` und in der aktuellen Version, sonst antwortet er mit HTTP 409.

### 25.6 So sieht es aus (ASCII-Mockup, SIMULATED DATA)

```
Agents                      │ Weather Risk Management KI-Agent
 👋 Welcome Agent           │   Bitte gib einen Ort ein (z. B. Bern).
 📄 Summarizer Agent        │                                   Du: Bern
 🌦 Weather Risk            │ ┌ SIMULATED DATA – keine realen Wetterdaten ┐
    Management Agent ◀      │ ✔ ERLEDIGT  Eingabe prüfen (Code)
                            │ ✔ ERLEDIGT  Wetterdaten laden (Code)
                            │     Quelle: SIMULATED DATA · … geladen.
                            │ ✔ ERLEDIGT  Datenqualität prüfen (Code)
                            │ ⤼ ÜBERSPRUNGEN ML-Risikomodell, optional (Code)
                            │ ✔ ERLEDIGT  Routing-Entscheidung (Code)
                            │     ➜ Risiko SEVERE → Vollprüfung …
                            │ ⇉ Parallel: Weather Data Analyst + Severe Weather Risk
                            │ ✔ ERLEDIGT  Severe Weather Risk KI-Agent
                            │     Risiko: SEVERE · Ereignisse: STORM · Confidence: LOW
                            │ ⇉ Parallel: Insurance / Claims / Prevention KI-Agent
                            │ ✔ ERLEDIGT  Claims Impact KI-Agent
                            │     Relevanz: HIGH · Schadenvolumen: UNKNOWN
                            │ ✔ ERLEDIGT  Devil's Advocate KI-Agent
                            │     Verdict: MONITOR SITUATION · …
                            │ ⏸ FREIGABE NÖTIG  Human-Freigabe
                            │ ┌ Human-Freigabe ─────────────────────────┐
                            │ │ Zusammenfassung (Weather Orchestrator)   │
                            │ │ Risiko SEVERE · Massnahmen · Confidence  │
                            │ │ [Freigeben] [Ablehnen] [Neu analysieren] │
                            │ │ Kommentar (optional): ____________       │
                            │ └─────────────────────────────────────────┘
 Datenquelle [Simuliert ▾]  Szenario [storm_severe ▾]
 [ Ort eingeben, z. B. Bern                                  ] [Send]
```

### 25.7 Grenzen

- Der Live-Stream besteht nur, solange die Anfrage offen ist. Bricht der Browser ab, läuft der Workflow weiter und wird gespeichert; über `/?agent=weather_risk_agent&workflow_id=<id>` lässt er sich nach Abschluss neu laden. Verpasste Events werden nicht nachgeliefert, und der Chatverlauf überlebt kein Neuladen der Seite.
- Der Lauf findet im Webprozess statt. Ein Neustart bricht ihn ab; er bleibt `RUNNING` (**PLANNED:** dauerhafter Job-Runner).
- Der Chat nimmt nur einen Ort an. Datenquelle und Szenario wählt man über dem Eingabefeld; eine freie Frage an den Workflow gibt es im Chat nicht.
- Die Browser-Darstellung des Ablaufs ist nur teilweise automatisiert getestet: Routen, Registrierung, Events und Endpoints prüfen die Tests über die echte App; Sprachwahl und übersetzte Darstellung prüft `tests/test_i18n_browser.py` mit Headless Edge (Kapitel 26). Ein vollständiger End-to-End-Test der Chat-Seite ist **PLANNED**.
- Die Kurzbegründung ist eine vom Agent gelieferte Zusammenfassung, nicht seine internen Überlegungen. Ihre fachliche Richtigkeit wird nicht bewiesen, nur ihr Format und einige Regeln.

### 25.8 Diskussionsfrage

**Erhöht ein sichtbarer Agent-Ablauf das Vertrauen – oder erzeugt er Scheinsicherheit?**

Anregungen für die Diskussion:

- **Für mehr Vertrauen:**
  - Man sieht, welche Schritte Code und welche KI sind.
  - Man sieht, warum Agents übersprungen wurden, wo Retries und Fallbacks griffen und dass ein Mensch entscheidet. Fehler werden nicht versteckt.
- **Gefahr der Scheinsicherheit:**
  - Viele grüne Häkchen wirken wie Prüfungen. Sie belegen aber nur, dass Schema- und Regelprüfungen bestanden wurden, nicht, dass die Aussagen stimmen.
  - Bei simulierten Daten ist der Ablauf genauso «sauber» wie bei echten.
  - Eine Reasoning Summary klingt begründet, ist aber selbst KI-Text.
- **Leitfragen:**
  - Welche Information auf der Freigabekarte würde Sie zum Ablehnen bewegen?
  - Wie verhindert man, dass «Freigeben» zur Routine-Bestätigung wird (Automation Bias)?
  - Sollte ein Kommentar beim Ablehnen Pflicht sein?

---

## 26. Mehrsprachigkeit

Die Chat-Oberfläche gibt es auf **Deutsch (Standard), Englisch, Französisch und Japanisch** (**IMPLEMENTED**). Die Sprache wählt man oben rechts im Header (Flagge + `DE ▾`, Einträge mit Flagge und als Endonyme: Deutsch · English · Français · 日本語; die Flaggen – Deutschland, Vereinigtes Königreich, Frankreich, Japan – sind nur ein visueller Hinweis, denn eine Sprache ist kein Land: Deutsch und Französisch sind auch Schweizer Landessprachen). Der Wechsel wirkt sofort und ohne Neuladen; Chatverlauf und laufender Workflow bleiben erhalten. Technische Details, Dateistruktur und «Sprache hinzufügen» stehen in der [README.md](README.md) (*Multilingual UI*).

### 26.1 Logik vs. Darstellung

Die wichtigste Entscheidung: **Die Logik kennt keine Sprachen.** Risikostufen, Status, Entscheidungen, Verdicts und Datenstatus bleiben englische Codes (`HIGH`, `SKIPPED`, `APPROVE`, `MONITOR_SITUATION`). Routing, Gates, Schwellen, Tests und Audit Trail arbeiten nur mit diesen Codes. Erst der Browser übersetzt sie für die Anzeige (`HIGH` → *Hoch / High / Élevé / 高*).

- Auch Meldungen schickt der Server als Code mit Parametern, z. B. `{"code": "summary.skipped_routing", "params": {"level": "LOW"}}`. Der Browser macht daraus *«Übersprungen – Risiko Niedrig (Routing-Regel)»* oder *«Skipped – risk Low (routing rule)»*.
- Folge: Ein Sprachwechsel kann das Verhalten des Workflows **nicht** verändern. Das ist getestet: Alle fünf Szenarien ergeben in allen vier Sprachen dieselbe Abfolge von Schritten, Status und Routing-Parametern und denselben Audit Trail (**IMPLEMENTED**, `tests/test_i18n.py`).

### 26.2 Statische UI-Texte vs. LLM-generierte Agent-Texte

| | Statische UI-Texte | Agent-Texte |
|---|---|---|
| Beispiele | Buttons, Status, Freigabekarte, Fehlermeldungen | Zusammenfassung, Massnahmen, Evidence, Unknowns |
| Herkunft | JSON-Dateien, von Menschen geschrieben | Gemini, zur Laufzeit erzeugt |
| Sprache | wechselt sofort mit der Sprachwahl | `output_language` beim Start des Laufs |
| Prüfung | identische Schlüssel in allen Dateien (Test) | Schema- und Regelprüfung, keine inhaltliche Prüfung |

Der Browser schickt beim Start `output_language` mit. Der Wert wird im State und im Audit Trail gespeichert und an jeden Agent übergeben. Die Prompts sind für alle Sprachen gleich; eine Regel verlangt Freitext in `output_language` und strukturierte Felder als exakte englische Codes. Wechselt man die Sprache, nachdem ein Ergebnis da ist, werden die Systemtexte sofort neu dargestellt; die Agent-Texte werden als geprüfte Anzeige-Übersetzung gezeigt (Kapitel 26.5). UI- und Systemtexte werden **nie** zur Laufzeit von einem LLM übersetzt (Nicht-Ziel).

In den Tests liefert das Fake-LLM feste Texte in allen vier Sprachen (**SIMULATED**). Wie gut Gemini wirklich auf Französisch oder Japanisch formuliert, ist **nicht evaluiert**.

### 26.3 Risiko: unterschiedliche LLM-Qualität je Sprache

Die Logik ist sprachneutral, die Agent-Texte sind es nicht.

- Sprachmodelle sind in Englisch meist am besten trainiert. In anderen Sprachen können Texte ungenauer, vager oder anders gewichtet sein.
- Fachbegriffe (Versicherung, Meteorologie) haben nicht in jeder Sprache eine eindeutige Entsprechung.
- Die Output-Validierung prüft nur Muster. Erfundene Zahlen oder «gemessen»-Behauptungen erkennt sie in de/en/fr/ja nur, soweit die Muster reichen; in Japanisch ist das besonders lückenhaft.
- Die Agents liefern ihre Bewertungen als Codes (z. B. `claims_relevance`, `verdict`). Diese Codes können je nach Antwortsprache anders ausfallen, weil das Modell in einer anderen Sprache «denkt». Die Regeln im Code bleiben gleich; die Agent-Einschätzung kann sich trotzdem unterscheiden.
- Die menschliche Freigabe liest eine Zusammenfassung, deren Qualität von der Sprache abhängt.

Bekannte Lücken (siehe README, *Known limitations (i18n)*):

- Die Übersetzungen sind nicht von Muttersprachlern geprüft (`TODO(i18n-review)`).
- Vom Code erzeugte technische Evidence-Texte und die Code-Fallback-Zusammenfassung sind deutsch.
- Welcome- und Summarizer-Agent werden nicht sprachgesteuert.

### 26.4 Diskussionsfrage

**Darf die Qualität einer Risikoeinschätzung von der gewählten Sprache abhängen – und wie würden wir das prüfen?**

Anregungen für die Diskussion:

- **Fairness:** Eine Kundin aus Genf oder ein japanischsprachiger Mitarbeiter darf keine schlechtere Einschätzung bekommen. Darf das Werkzeug dann in einer Sprache angeboten werden, deren Qualität man nicht kennt?
- **Was ist sprachunabhängig garantiert?** Risikostufe, Routing und Freigabepflicht kommen aus dem Code und sind getestet gleich. Unterschiede können nur in den Agent-Texten und in den Agent-Codes entstehen.
- **Wie prüfen?** Mögliche Ansätze:
  - ein Evaluationsset gleicher Szenarien in allen vier Sprachen;
  - Vergleich der strukturierten Codes je Sprache (Verdict, Relevanz, Massnahmen-Kategorien), z. B. Übereinstimmungsrate;
  - Bewertung der Freitexte durch Fachleute pro Sprache mit derselben Checkliste;
  - Rückübersetzung als Hilfsmittel, nicht als Beweis;
  - Monitoring in Produktion: Freigabe- und Ablehnungsquoten je Sprache.
- **Ausweichstrategie:** Lieber englisch analysieren und nur übersetzen? Oder die Analyse nur in geprüften Sprachen anbieten und andernfalls klar warnen?

### 26.5 Mehrsprachiger Chat

Jede Nachricht im Chat erscheint in der gewählten Sprache, auch die bereits im Verlauf (**IMPLEMENTED**). Dafür gehört jede Nachricht zu genau einer Kategorie:

| Kategorie | Beispiele | Übersetzung |
|---|---|---|
| **A – System- und Ablaufnachrichten** | Begrüssung, Schritte, Status, Routing, «Übersprungen», Fehler, Freigabekarte, Bestätigung der Entscheidung | Code + Sprachdatei, **deterministisch**, ohne LLM |
| **B – Agent-Ergebnisse** | Kurz-Ergebnisse, Evidence, Unknowns, Massnahmen, Zusammenfassung | LLM-Text in `output_language`; für andere Sprachen eine **geprüfte Anzeige-Übersetzung** |
| **C – Benutzereingaben** | Ort, Kommentar | **nie** übersetzt |

**Systemnachrichten = Code + Sprachdateien.**

- Der Server speichert und sendet keinen fertigen Satz, sondern einen Schlüssel mit Parametern, z. B. `message.routing_approval` mit `level=HIGH`.
- Der Browser setzt den Satz bei jeder Anzeige neu zusammen. Ein Sprachwechsel übersetzt deshalb den ganzen Verlauf sofort, ohne LLM und immer gleich.
- Datum und Zahlen werden als ISO- bzw. Zahlwert übertragen und je Locale formatiert.

**Agent-Texte = LLM + Übersetzung mit Validierung.**

- Die Agents schreiben in der Sprache, die beim Start aktiv war.
- Wechselt man die Sprache, übersetzt ein eigener, klar abgegrenzter Schritt (`TranslationService`) **alle** Agent-Texte des Workflows in **einem** Aufruf. Das Ergebnis wird gecacht, pro Workflow und Sprache nur einmal.
- Danach prüft der Code:
  - gleiche Einträge,
  - gleiche Zahlen,
  - gleiche Codes (z. B. `SEVERE`).
- Weicht etwas ab, wird die Übersetzung verworfen und das Original gezeigt.
- Übersetzte Texte tragen ein Badge «Übersetzt aus Deutsch»; per Klick sieht man das Original.
- Die Übersetzung ist **kein neuer Workflow-Lauf**: Risikostufe, Routing, Gates und Freigabe bleiben unverändert (getestet).
- Dasselbe gilt für die Antworten der LLM-Chat-Agents (Welcome, Summarizer): Jede Anfrage enthält die UI-Sprache, das LLM soll in ihr antworten. Ältere Antworten im Verlauf werden beim Sprachwechsel gebündelt übersetzt, mit denselben Prüfungen und demselben Badge.
- In den Tests übersetzt ein Fake-Übersetzer (**SIMULATED**).

**Warum der Originaltext massgebend bleibt.**

- Nur der Originaltext ist das, was der Agent tatsächlich geliefert hat und was die Schema- und Regelprüfung des Workflows bestanden hat.
- Eine Übersetzung ist ein zweiter KI-Schritt mit eigener Fehlerquelle. Unsere Prüfung erkennt geänderte Codes und Zahlen, aber **keine Bedeutungsverschiebung**: Aus «wahrscheinlich» kann «möglicherweise» werden, ohne dass ein Code oder eine Zahl ändert.
- Deshalb bleibt im State und im Audit Trail das Original gespeichert. Jede Übersetzung wird als eigener Eintrag protokolliert (Quell- und Zielsprache, Zeitpunkt, Modell, Prüfung OK oder verworfen).
- Bei der Freigabe wird zusätzlich gespeichert, in welcher UI-Sprache entschieden wurde (`ui_language`). So lässt sich später nachvollziehen, ob jemand auf Basis einer Übersetzung entschieden hat.

### 26.6 Diskussionsfrage

**Wer ist verantwortlich, wenn eine maschinelle Übersetzung eine Risikoeinschätzung abschwächt?**

Anregungen für die Diskussion:

- **Mögliche Verantwortliche:**
  - die Person, die freigibt (sie hätte das Original anschauen können);
  - das Team, das die Übersetzung eingebaut hat (es wusste, dass die Prüfung keine Bedeutung erkennt);
  - die Organisation, die das Werkzeug in dieser Sprache anbietet;
  - der Modellanbieter.
- **Was das System heute tut:**
  - Badge «Übersetzt aus …» und das Original einen Klick entfernt;
  - das Original bleibt massgebend; `ui_language` im Audit Trail;
  - Codes wie `SEVERE` bleiben unübersetzt und unverändert.
  - Reicht das, oder ist es nur ein Feigenblatt?
- **Leitfragen:**
  - Sollte eine Freigabe auf Basis einer Übersetzung nur erlaubt sein, wenn die Person das Original geöffnet hat?
  - Wie würde man Abschwächungen messen (z. B. Fachleute bewerten Original und Übersetzung mit derselben Skala)?
  - Wäre es besser, bei hohen Risikostufen gar nicht zu übersetzen, sondern in der UI-Sprache neu zu analysieren – mit dem Risiko, dass die Analyse selbst anders ausfällt (Kapitel 26.3)?

## 27. Ortssuche im Chat («@»)

Mit «@» und einem Ortsnamen schlägt das Eingabefeld passende Orte vor (**IMPLEMENTED**). Die Vorschläge erscheinen direkt über dem Eingabefeld, Schweizer Orte zuerst, mit Flagge, Kanton und Land. Der gewählte Ort wird als Chip `[📍 Olten, SO]` eingefügt; seine Koordinaten gehen mit der Nachricht an den Workflow.

- **Warum über den Server?** Der Browser ruft den Geocoder nicht selbst auf. So geht die Eingabe nur an eine Stelle, die Antworten werden geprüft und zwischengespeichert, und die Tests brauchen kein Netz.
- **Warum Koordinaten?** Ortsnamen sind mehrdeutig (Wil SG / Wil ZH). Mit den Koordinaten wählt das MCP-Tool den richtigen Ort; ohne sie meldet es weiterhin `ambiguous_place` statt zu raten.
- **Nachvollziehbarkeit:** Der gewählte Ort steht als `request.location` im State und im Audit-Eintrag `input_validation`.
- **Grenzen:** Analysiert werden nur Schweizer Orte und nur der erste Chip. Ausländische Vorschläge sind als «nicht analysierbar» markiert. Eine zweite Quelle (GeoAdmin) ist **PLANNED**.

Details, Endpoint und Tests: [README.md](README.md) (*Place search with live suggestions*).
