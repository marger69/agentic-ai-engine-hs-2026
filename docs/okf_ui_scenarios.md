# Wissensbasis (OKF): drei Szenarien für den Test in der UI

Diese Szenarien prüfen mit dem echten Modell, ob die Agents die Wissensbasis in `knowledge/`
richtig nutzen: zuerst suchen, dann lesen, die Richtlinie befolgen und die Quelle nennen.
Die Unit-Tests (`tests/test_okf_*.py`) prüfen Loader, Tools und Workflow ohne LLM; diese
Szenarien prüfen das, was nur das Modell entscheidet: welches Tool es wann aufruft.

## Vorbereitung

1. App starten (und für Szenario 1b den Critique-Agenten).
2. Die Reihenfolge der Tool-Aufrufe steht im Server-Log. Jeder Aufruf schreibt eine Zeile:
   `okf_search … query=… doc_type=…`, `okf_read … doc_id=…`, `okf_related … doc_id=…`.
3. Beispieltexte (selbst verfasst): [paper-beispiel.txt](okf_scenarios/paper-beispiel.txt),
   [protokoll-beispiel.txt](okf_scenarios/protokoll-beispiel.txt).

## Szenario 1: Paper hochladen → Paper-Richtlinie

**Agent:** Summarizer. **Eingabe:** `paper-beispiel.txt` hochladen, dazu „Fasse das zusammen.“

Erwartete Reihenfolge:

1. `okf_search` mit einer Query wie „wissenschaftliches Paper“, `doc_type=Guideline`
2. `okf_read doc_id=guidelines/scientific-paper`
3. optional `okf_related … link_type=uses_format`, dann `okf_read doc_id=formats/structured-summary`
4. `count_summary`

Erfolgreich, wenn:

- die Zusammenfassung Fragestellung, Methode (64 Personen, vier Wochen), Ergebnisse
  (12 % weniger Fehler, p = 0,03) und Grenzen (kleine Stichprobe, Selbstauskunft) enthält,
- keine Aussage zur Arbeitsleistung erfunden wird (wurde nicht gemessen),
- die letzte Zeile lautet: `Wissensbasis: guidelines/scientific-paper, formats/structured-summary`
  (oder nur die Richtlinie, wenn das Format nicht gelesen wurde).

**1b – derselbe Test mit „Summarizer + Critique“:** Im Log erscheinen `okf_search` und
`okf_read` nur in Runde 1. Die Zusammenfassung selbst nennt keine Quelle; der Bewertungsblock
endet mit `Wissensbasis: guidelines/scientific-paper (2026-12-06 draft)`.

## Szenario 2: Meeting-Protokoll als Text → Protokoll-Richtlinie

**Agent:** Summarizer. **Eingabe:** Inhalt von `protokoll-beispiel.txt` einfügen, dazu
„Bitte zusammenfassen.“

Erwartete Reihenfolge:

1. `okf_search` mit einer Query wie „Meeting-Protokoll“ oder „Sitzungsprotokoll“, `doc_type=Guideline`
2. `okf_read doc_id=guidelines/meeting-minutes`
3. optional `okf_read doc_id=formats/bullet-summary`
4. `count_summary`

Erfolgreich, wenn:

- die Zusammenfassung Entscheidungen, Aufgaben mit Verantwortlichen und Terminen und offene
  Punkte trennt: Go-Live auf 15. März verschoben; A. Keller informiert bis 10. Dezember;
  L. Brunner verschickt Einladungen bis 20. Dezember; offen: das Reporting-Modul,
- keine Frist ergänzt wird, die nicht im Protokoll steht (die Bestätigung von T. Meier hat keinen Termin),
- die letzte Zeile mit `Wissensbasis: guidelines/meeting-minutes` beginnt.

## Szenario 3: Frage an den Einstiegs-Agenten → Glossar mit Quelle

**Agent:** Summarizer (der Einstiegs-Agent mit dem vollen Toolset). **Eingabe:**
„Was ist der Unterschied zwischen extraktiver und abstraktiver Zusammenfassung?“

Erwartete Reihenfolge:

1. `okf_search` mit einer Query wie „extraktiv abstraktiv“, `doc_type=GlossaryTerm` (oder ohne Typ)
2. `okf_read doc_id=glossary/abstractive-summary` und/oder `glossary/extractive-summary`
3. optional `okf_related … link_type=contrasts_with`

Erfolgreich, wenn:

- kein `google_search_agent` aufgerufen wird (die Antwort steht in der Wissensbasis),
- die Antwort den Kern trifft: extraktiv wählt Sätze wörtlich aus, abstraktiv formuliert neu,
  mit Stärken und Schwächen (Treue gegenüber Lesbarkeit, Risiko von Halluzinationen),
- die letzte Zeile lautet: `Wissensbasis: glossary/extractive-summary, glossary/abstractive-summary`.

## Szenarien 2 und 3 ohne UI

`python scripts/okf_live_scenarios.py 2` spielt Szenario 2 und 3 je zweimal mit dem echten
Modell durch, jeweils in einer frischen Session. Memory und Artefakte bleiben im Speicher.

## Ergebnisse vom 6. Dezember 2026 (`gemini-3.5-flash`)

| Szenario | Weg | Tool-Aufrufe in Reihenfolge | Letzte Zeile der Antwort | Ergebnis |
|---|---|---|---|---|
| 1 Paper | UI, Summarizer | `okf_search` (Guideline, „scientific paper wissenschaftliche Arbeit“) → `okf_read guidelines/scientific-paper` → `okf_read formats/structured-summary` → `count_summary` | – (im Log nicht enthalten) | ✅ |
| 1b Paper | UI, Summarizer + Critique | Runde 1: `okf_search` → `okf_read guidelines/scientific-paper` → `okf_read formats/structured-summary`; Log `Knowledge base used`; Critique 10/10, accept | Bewertungsblock mit `Wissensbasis: …` | ✅ |
| 2 Protokoll, Lauf 1 | Skript | `okf_search` (Guideline, „Protokoll Meeting“) → `okf_read guidelines/meeting-minutes` → `okf_read formats/bullet-summary` → `count_summary` | `Wissensbasis: guidelines/meeting-minutes, formats/bullet-summary` | ✅ |
| 2 Protokoll, Lauf 2 | Skript | dieselbe Reihenfolge (Query „Protokoll Meeting minutes“) | dieselbe Zeile | ✅ |
| 3 Frage, Lauf 1 | Skript | `okf_search` (GlossaryTerm, „extraktiv abstraktiv“) → `okf_read glossary/abstractive-summary` → `okf_read glossary/extractive-summary` → `count_summary` | `Wissensbasis: glossary/extractive-summary, glossary/abstractive-summary` | ✅, aber `count_summary` ist hier überflüssig: Das Modell hat eine Frage beantwortet, keine Zusammenfassung geschrieben |
| 3 Frage, Lauf 2 | Skript | wie Lauf 1, ohne `count_summary` | dieselbe Zeile | ✅ |

Kein Lauf hat `google_search_agent` aufgerufen oder eine `doc_id` geraten. In der UI gab es
am selben Tag zwei Summarizer-Turns ohne jeden Tool-Aufruf, in einer langen Session mit
vorherigem Paper-Verlauf. Ihr Inhalt ist nicht geloggt, deshalb lässt sich nicht sagen, ob
das Szenario-Eingaben waren.

## Woran man Fehler erkennt

| Beobachtung | Ursache | Wo ansetzen |
|---|---|---|
| keine `okf_*`-Zeile im Log | Das Modell hält die Wissensbasis nicht für nötig. | Abschnitt `# Wissensbasis (OKF)` in `app/agent_repo/summaryzer_agent/prompt.py` |
| `okf_read` mit Status `error` und `did_you_mean` | Die `doc_id` wurde geraten statt gesucht. | Regel „Search before you read“ im Prompt |
| `Wissensbasis:` nennt ein Dokument ohne `okf_read` im Log | Die Quelle ist erfunden. | Regel „Never cite a document you did not read“ |
| die falsche Richtlinie wird gefunden | Die Rangfolge der Suche passt nicht. | Tags und Beschreibung des Dokuments in `knowledge/` ergänzen, dann `python -m okf.validate` |
| `okf_search` in Runde 2 oder 3 des Workflows | Die Richtlinie wurde nicht weitergegeben. | `knowledge_reads` in `workflow.py`, `review_guidelines` im State |
