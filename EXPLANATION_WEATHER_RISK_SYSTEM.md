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
    User([Benutzer]) --> FE[Frontend<br/>Dashboard weather_risk.html]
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
    BE --> FE
```

**Schritt für Schritt**

1. Der *Benutzer* gibt im *Frontend* Ort, Frage und Datenquelle ein (echt oder simuliert), entweder im Dashboard oder im Chat beim **Weather Risk Management Agent**. Dieser Chat-Agent ist nur eine Dialogschicht: Sein einziges Tool startet denselben Workflow; Freigaben bleiben im Dashboard beim Menschen.
2. Das *Backend* prüft ein optionales Demo-Token (ohne konfiguriertes Token ist die API offen), legt den Workflow im *Speicher* an und startet die *Workflow Engine*.
3. Die Engine holt Daten vom *Weather Provider*. Der Provider ist austauschbar (Interface `WeatherProvider`).
4. Ein optionales *ML-Modell* kann eine strukturierte Vorhersage liefern. Ohne Modell wird der Schritt übersprungen.
5. *Regeln und Routing* (Code) bestimmen Ereignisse, Stufen, Agents und Themen.
6. Die *Agents* rufen das *LLM* mit minimalen Eingaben auf und liefern strukturierte, validierte Ergebnisse.
7. *Observability* protokolliert Schritte, Entscheidungen und Fehler; der Zustand wird gespeichert.
8. Bei hohem Risiko wartet der Workflow auf die *menschliche Freigabe*; der Mensch entscheidet im Dashboard.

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
- Fan-out und Fan-in (`Engine.run_stage`, `asyncio.gather`)
- Retry, Timeouts und Fallbacks (`Engine.attempt`)
- Qualitätsprüfungen (`gates.py`) und das menschliche Gate
- Zustandsänderungen (nur der Code schreibt in den State)

Was die **KI** entscheidet: Formulierung und Einordnung innerhalb ihrer Rolle (Interpretation, Kontextualisierung, Erklärung). Sie ändert keine Stufen, kein Routing und keine Freigaben.

Eine bewusste Ausnahme: Die Governance-Prüfung kann nur **zusätzlich** eine menschliche Prüfung auslösen („escalate-only"). Sie kann nie eine Prüfung entfernen.

---

## 6. Workflow Schritt für Schritt (illustratives Szenario)

Szenario **`storm_severe`**, Ort Bern, **SIMULATED DATA** (synthetisch, nicht real): 8,0 °C, Wind 30 km/h, Böen in der Prognose bis 118 km/h, Ort auf 549 m ü. M.

| # | Schritt | Was passiert? | Warum? | Wer? |
|---|---|---|---|---|
| 1 | `input_validation` | Ort und Frage werden geprüft | schlechte Eingaben früh stoppen | Code |
| 2 | `fetch_weather` | aktuelle Werte und 24-h-Prognose vom Provider | Datengrundlage | Code (Provider) |
| 3 | `data_quality_gate` | Typen, Einheiten, Zeitstempel, Herkunft | keine Analyse auf schlechten Daten | Code |
| 4 | `ml_assessment` | optional ML-Vorhersage (hier: übersprungen) | Klassifikation durch bestehendes Modell | ML / Code |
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

Projektbeispiel: Weather Risk → parallel **Insurance Impact + Claims Impact + Prevention** → Aggregation (`fan_in`).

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

**ML:** Vorhersage, sofern ein Modell konfiguriert ist (**IMPLEMENTED** als Adapter; es wird kein Modell mitgeliefert).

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
- **Workflow Status:** Statusfeld und Dashboard.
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
| 8 Agents mit strukturierten, validierten Outputs | **IMPLEMENTED** |
| Workflow State, Audit Trail, strukturierte Logs | **IMPLEMENTED** |
| Human Approval (persistent, versioniert) | **IMPLEMENTED**; keine Identität, API standardmässig offen, optionales Token (**PROTOTYPE**) |
| Weather Provider Interface, MCP-Provider | **IMPLEMENTED** |
| Simulierter Provider | **PROTOTYPE / SIMULATED** |
| Historische Wetterdaten | **PLANNED** (Interface-Methode liefert `not_supported`) |
| ML-Adapter | **IMPLEMENTED** (kein Modell mitgeliefert) |
| Hitze-, Frost-, Wind-Schwellen | **PROTOTYPE** (illustrativ) |
| Böen-Screening (MeteoSchweiz) | **PROTOTYPE** (indikativ, nur bis 1000 m) |
| Hagel, Starkregen, Gewitter, Schnee, Hochwasser, Trockenheit | **PLANNED** (heute `UNKNOWN`) |
| Automatisierungsstufe 3 (autonome Aktionen) | **PLANNED / bewusst nicht umgesetzt** |
| Live-Fortschritt je Schritt, Metriken, externes Audit | **PLANNED** |
| Cloud-Run-/Cloud-Storage-Betrieb live getestet | **nicht getestet** |
