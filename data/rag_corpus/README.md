# RAG-Beispielkorpus: Dokumentarchiv Projekt NOVA

Beispielkorpus für die **Vertex AI RAG Engine** (Lecture 4, «Implement Vertex AI RAG Engine»).
Der Summarizer durchsucht ihn mit dem Tool `rag_search` (siehe
[`app/context/rag/rag_tools.py`](../../app/context/rag/rag_tools.py)).

**Alle Dokumente sind frei erfunden.** Talwerk Energie AG, Meridian Messtechnik GmbH, Seewil,
Oberdorf, Hangwil, der Seewiler Anzeiger, alle Personen, Zahlen und Verträge sind fiktiv.
Ähnlichkeiten mit realen Firmen, Orten oder Personen sind zufällig. Die AGB und der Vertrag sind
weder gültig noch als Muster gedacht.

## Wozu dieser Korpus

OKF ([`knowledge/`](../../knowledge/)) sagt dem Summarizer, **wie** er zusammenfasst: Richtlinien
pro Dokumenttyp, Kriterien, Formate. Der RAG-Korpus enthält, **was** er durchsuchen und
zusammenfassen kann: das Dokumentarchiv eines erfundenen Stadtwerks. Die zehn Dokumente decken
die sechs Dokumenttypen der OKF-Richtlinien ab, damit beide zusammenspielen. Ein Beispiel:
«Fasse die AGB zusammen» → `rag_search` findet die AGB, `okf_search` findet die Richtlinie für
Verträge und AGB.

## Inhalt

| Datei | Dokumenttyp (OKF-Richtlinie) | Inhalt |
|---|---|---|
| `protokoll-lenkungsausschuss-2026-09.md` | Meeting-Protokoll | Lieferantenentscheid, Budget CHF 6,4 Mio., Pilotstart, Datenschutzbeschluss |
| `protokoll-projektteam-nova-2026-10.md` | Meeting-Protokoll | Lieferverzug, Fehler E204, Verschiebung des Pilots auf 16.11. |
| `email-thread-lieferverzug-gateways.md` | E-Mail-Thread | Verzug von 400 Gateways, Konventionalstrafe |
| `liefervertrag-meridian-auszug.md` | Vertrag | Preise, Gewährleistung, Konventionalstrafe (Ziffer 7) |
| `agb-stromlieferung-privatkunden.md` | AGB | Messung, Datenschutz (15-Minuten-Werte), Kündigung, Haftung |
| `technische-doku-gateway-smg-400.md` | Technische Doku | Architektur, Sicherheit, Inbetriebnahme, Fehlercodes |
| `technische-doku-stoerungsmelde-api.md` | Technische Doku | REST-API für Störungsmeldungen, Statusmodell |
| `news-foehnsturm-stromausfall-seewil.md` | News-Artikel | Sturm, 3'400 Haushalte ohne Strom, Erdkabel-Diskussion |
| `medienmitteilung-pilotstart-nova.md` | News-Artikel | Pilotstart, Datenschutz, Kosten |
| `paper-lastprognose-waermepumpen.md` | Wissenschaftliches Paper | Vergleich von drei Prognosemodellen |

## Querbezüge (für Fragen über mehrere Dokumente)

- **Pilotstart:** geplant 2.11. (Lenkungsausschuss) → verschoben auf 16.11. (Projektteam,
  E-Mails) → Start (Medienmitteilung).
- **Konventionalstrafe:** Regel im Vertrag (Ziffer 7) → Vorbehalt und Entscheid im E-Mail-Verlauf
  → Pendenz im Projektteam-Protokoll.
- **Fehler E204:** Projektteam-Protokoll ↔ Gateway-Doku ↔ E-Mail (Firmware 2.3.1).
- **15-Minuten-Werte:** Beschluss 4.4 ↔ AGB Ziffer 5 ↔ Gateway-Doku ↔ Paper (Datengrundlage).
- **Föhnsturm:** News-Artikel ↔ Störungsmelde-API (Lastverhalten) ↔ Erdkabel-Antrag im
  Lenkungsausschuss.

Beispielfragen: «Warum startete der Pilot später?», «Wie hoch ist die Strafe für Meridian?»,
«Was passiert mit meinen Verbrauchsdaten?», «Was bedeutet Fehler E204?»

## Importieren

```powershell
# zeigt nur an, was passieren würde (kein Cloud-Aufruf)
.\.venv\Scripts\python.exe scripts\rag_import_sample_corpus.py --dry-run --direct
# lädt jede Datei direkt ins bestehende Korpus (fehlende Dateien; vorhandene werden übersprungen)
.\.venv\Scripts\python.exe scripts\rag_import_sample_corpus.py --direct
# nur beim ersten Mal: legt das Korpus zusätzlich an
.\.venv\Scripts\python.exe scripts\rag_import_sample_corpus.py --create-corpus --direct
```

Der Import braucht `RAG_ENABLED=true`. Ohne Korpus bricht das Skript ab, ausser mit
`--create-corpus`. Dieses Projekt nutzt den Serverless-Modus in `us-central1` (`RAG_LOCATION`),
der ohne Abfragen nur die Vektorspeicherung kostet; **im Spanner-Modus kostet ein Korpus auch ohne
Abfragen die ganze Instanz.** Ohne `--direct` geht der Import über Cloud Storage und braucht
Leserechte des RAG-Service-Agents auf den Bucket. Siehe README, Abschnitt «Vertex AI RAG Engine».
Diese `README.md` selbst wird nicht importiert.
