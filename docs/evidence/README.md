# Belege aus echten Läufen

Dieser Ordner enthält Aufzeichnungen aus der laufenden App und dem echten Modell. Sie zeigen,
was sonst nur in flüchtigen Server-Logs steht. Die Unit-Tests prüfen dasselbe ohne Modell;
diese Belege zeigen, dass es auch mit dem Modell so läuft.

| Aufgabe | Beleg | Was man dort sieht |
|---|---|---|
| A1 Zusammenfassung nach Upload | [run-2026-12-06.md](run-2026-12-06.md), Abschnitt 1 | Upload von `paper-beispiel.txt`; strukturierte Zusammenfassung mit Fragestellung, Methode, Ergebnissen, Grenzen; nichts erfunden (Arbeitsleistung „nicht gemessen“) |
| Evaluation über `adk web` (Folie 194) | [adk-web-eval-2026-12-11.md](adk-web-eval-2026-12-11.md) | `adk web` findet App und Eval-Set; der Lauf über den Eval-Endpunkt der Web-UI besteht alle 5 Fälle (Trajektorie 1.0, Rubriken 1.0) |
| A6 State und Session | [session-dump-2026-12-06.md](session-dump-2026-12-06.md) | jedes Event mit Autor, Tool-Aufruf und `state_delta`; `user:summary_length` aus Session 1 ist in Session 2 vorhanden, `summary_count` beginnt neu, kein `temp:`-Wert wird gespeichert |
| A6 Session-Log der App | [run-2026-12-06.md](run-2026-12-06.md), Abschnitt 4 | `Session state after turn` mit `event_count`, `state_keys` und `tool_calls` pro Turn |
| A7 Memory über zwei Sessions | [run-2026-12-06.md](run-2026-12-06.md), Abschnitt 3 | Memory Bank vorher leer; Session 1 speichert die Vorliebe (`remember_fact`); Session 2 auf einer neuen Verbindung findet sie mit `load_memory` und wendet sie ohne Tool-Aufruf an (`preload_memory`) |
| A8 Datei im Bucket | [run-2026-12-06.md](run-2026-12-06.md), Abschnitt 2 | `GET /api/v1/artifacts` und das GCS-Objekt `…/<session>/paper-beispiel.txt/0` (2231 Bytes, `text/plain`) |
| A9 Wissensbasis (OKF) | [run-2026-12-06.md](run-2026-12-06.md), Abschnitte 1, 3 und 4; [session-dump-2026-12-06.md](session-dump-2026-12-06.md) | Reihenfolge `okf_search` → `okf_read` → `count_summary`; jede Antwort endet mit `Wissensbasis: …`; weitere Läufe in [okf_ui_scenarios.md](../okf_ui_scenarios.md) |

## Erzeugen

Die App muss laufen (`uvicorn agentic_ai_main:app --port 8000`), mit `ARTIFACT_SERVICE=gcs`
und erreichbarer Memory Bank.

```bash
python scripts/collect_evidence.py --server-log <Datei, in die die App loggt>
python scripts/dump_session.py
```

- `collect_evidence.py` nutzt dieselbe WebSocket-Schnittstelle wie der Browser. Jede neue
  Verbindung ist eine neue Session, wie ein Neuladen der Seite. Projekt- und Bucket-Namen
  werden maskiert. Kosten: etwa sechs Modellaufrufe. Der Lauf speichert eine Vorliebe in der
  echten Memory Bank unter `user-12345` (siehe Beobachtungen).
- `dump_session.py` startet den Summarizer im eigenen Prozess mit In-Memory-Diensten. Der Grund:
  Die App hält die Sessions der Dokument-Agents privat im Server-Prozess, von aussen kommt man
  nicht heran. Dieses Skript schreibt nichts in die Cloud.

## Beobachtungen aus dem Lauf vom 6. Dezember 2026

- **Die Vorliebe wirkt, aber nicht wörtlich.** Session 2 liefert drei Bullet Points, unter dem
  zweiten stehen jedoch drei Unterpunkte (die Aufgaben). Die Protokoll-Richtlinie verlangt
  Aufgaben mit Verantwortlichen und Terminen. Das Modell hat beides kombiniert, statt eines
  davon aufzugeben.
- **`remember_fact`, nicht `memorize_session`.** Bei „Merk dir das“ wählte das Modell das
  direkte Speichern. Der Fakt war deshalb nach 2 Sekunden abrufbar. Die Extraktion aus der
  ganzen Session (`memorize_session`, etwa eine Minute) ist in diesem Lauf nicht vorgekommen.
- **Die Artefaktliste enthält auch zwei ältere PDFs** (`user:zusammenfassung-e2e-bern-…`). Sie
  stammen aus einem früheren E2E-Test. Weil sie den Präfix `user:` tragen, erscheinen sie in
  jeder Session desselben Users. Im Bucket liegen sie unter `…/user-12345/user/…`, nicht unter
  der Session.
- **Nebenwirkung des Laufs:** Der Lauf speichert die Vorliebe „drei Bullet Points“ in der Memory
  Bank von `summaryzer_agent_app` für `user-12345`. Weil alle Browser denselben User teilen, wirkt
  sie danach für jede Zusammenfassung. Der Eintrag vom 6. Dezember wurde nach dem Lauf wieder
  gelöscht. Wer das Skript erneut ausführt, sollte das danach auch tun.

## Screenshots aus der UI (noch offen)

Diese Bilder kann nur ein Mensch im Browser aufnehmen. Ablage in diesem Ordner:

| Datei | Inhalt |
|---|---|
| `a1-upload-summary.png` | Summarizer: Upload einer Datei und die fertige Zusammenfassung |
| `a7-memory-session2.png` | nach „New Session“: Antwort auf „Was weisst du über mich?“ |
| `a8-artifacts-panel.png` | Artefakt-Liste in der Seitenleiste, dazu die Cloud Console mit dem Bucket-Ordner |
| `a9-critique-guideline.png` | Summarizer + Critique: Bewertungsblock mit `Wissensbasis: …` |
