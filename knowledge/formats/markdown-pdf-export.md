---
type: OutputFormat
title: Format – Markdown- und PDF-Export
description: Wie eine Zusammenfassung als Markdown- oder PDF-Datei gespeichert wird und welche Markdown-Elemente der Export unterstützt.
tags: [export, markdown, pdf, datei, speichern, artifact, format, output-format]
status: draft
generated:
  by: "agent:claude-opus-5-5"
  at: "2026-12-06"
x-aae-relations:
  - {type: relates_to, target: structured-summary.md}
  - {type: evaluated_by, target: ../criteria/clarity.md}
---

# Zweck

Zusammenfassungen können nicht nur im Chat erscheinen, sondern als **Datei gespeichert**
werden. Der Summarizer nutzt dafür das Tool `save_document` des Artifact Service: Es legt die
Zusammenfassung als Markdown (`.md`) oder als PDF (`.pdf`) ab. Gespeicherte Dateien sind
versioniert und lassen sich später mit `load_document` wieder laden.

# Wann welches Format

| Format | geeignet für | Hinweis |
|---|---|---|
| Markdown | Weiterbearbeitung, Versionierung in Git, Wiki | Quelltext bleibt lesbar |
| PDF | Weitergabe, Ablage, Druck | nicht mehr editierbar |

Ohne ausdrücklichen Wunsch der Nutzerin wird **nicht** gespeichert; die Zusammenfassung bleibt
dann im Chat.

# Regeln für exportfähiges Markdown

Der PDF-Export unterstützt eine bewusst kleine Teilmenge von Markdown. Damit die Datei
sauber aussieht:

1. **Überschriften** mit `#`, `##`, `###` – passt zur [strukturierten Summary](structured-summary.md).
2. **Aufzählungen** mit `-` oder `1.`, höchstens eine Verschachtelungsebene.
3. **Hervorhebung** mit `**fett**` und `*kursiv*` sparsam einsetzen.
4. **Keine Bilder, kein HTML, keine Fussnoten**; Tabellen nur, wenn sie klein sind.
5. **Erste Zeile als Titel** (`# Zusammenfassung: <Dokumentname>`), damit Datei und Inhalt
   zusammenpassen.
6. **Dateiname** kurz, ohne Leerzeichen, mit passender Endung, z. B.
   `summary-vertrag-2026.pdf`.

# Beispiel

```markdown
# Zusammenfassung: Mietvertrag Bürofläche

## Kontext
Mietvertrag zwischen ... für 240 m² Bürofläche.

## Wichtigste Regelungen
- Laufzeit 5 Jahre, Kündigungsfrist 6 Monate.
- Miete CHF 4'800 pro Monat, indexiert.
```

# Bewertung

Der Export ändert den Inhalt nicht. Bewertet wird vor allem [Clarity](../criteria/clarity.md):
Ist die gespeicherte Datei ohne Chatverlauf verständlich, mit Titel und Quelle?

# Verwandte Dokumente

- [Strukturierte Summary](structured-summary.md)
- [Clarity](../criteria/clarity.md)
