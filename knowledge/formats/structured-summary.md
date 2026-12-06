---
type: OutputFormat
title: Format – strukturierte Summary
description: Zusammenfassung mit festen Zwischenüberschriften, z. B. Kontext, Inhalt, Ergebnis, Offene Punkte.
tags: [struktur, abschnitte, überschriften, format, output-format]
status: draft
generated:
  by: "agent:claude-opus-5-5"
  at: "2026-12-06"
x-aae-relations:
  - {type: evaluated_by, target: ../criteria/clarity.md}
  - {type: evaluated_by, target: ../criteria/coverage.md}
  - {type: relates_to, target: ../guidelines/scientific-paper.md}
  - {type: see_also, target: bullet-summary.md}
  - {type: see_also, target: markdown-pdf-export.md}
---

# Zweck

Die **strukturierte Summary** gliedert die Zusammenfassung in feste Abschnitte mit
Zwischenüberschriften. Leser finden so gezielt den Teil, der sie interessiert, und der
Summarizer vergisst keine Pflichtteile. Sie eignet sich für lange, inhaltlich dichte
Dokumente wie Paper, Verträge oder technische Dokumentation.

# Grundgerüst

Die Abschnitte hängen vom Dokumenttyp ab; die jeweilige Richtlinie legt sie fest. Das
allgemeine Gerüst:

```markdown
## Kontext
Worum geht es, wer ist beteiligt, warum ist das Dokument entstanden?

## Inhalt
Die wichtigsten Aussagen, Methoden oder Regelungen.

## Ergebnis
Befunde, Entscheidungen, Konsequenzen.

## Offene Punkte / Grenzen
Was unklar, nicht geregelt oder ausdrücklich eingeschränkt ist.
```

Für ein wissenschaftliches Paper heissen die Abschnitte zum Beispiel *Fragestellung*,
*Methode*, *Ergebnisse*, *Grenzen* – siehe
[Richtlinie wissenschaftliches Paper](../guidelines/scientific-paper.md).

# Regeln

1. **Abschnitte nie erfinden.** Enthält das Original zu einem Abschnitt nichts, steht dort
   „Im Dokument nicht angegeben.“ statt einer Vermutung.
2. **Innerhalb eines Abschnitts** Fliesstext oder kurze Aufzählung, nicht beides gemischt.
3. **Gesamtlänge** typischerweise 150 bis 400 Wörter.
4. Überschriften als Markdown `##`, damit der Export sauber funktioniert.

# Wann nicht

Für kurze Texte (unter etwa 300 Wörtern) ist die Struktur Überbau; dann ist eine
[Bullet-Summary](bullet-summary.md) oder ein TL;DR passender.

# Bewertung

Die feste Gliederung stützt [Clarity](../criteria/clarity.md) und macht Lücken bei
[Coverage](../criteria/coverage.md) sichtbar. Für die Ausgabe als Datei siehe
[Markdown/PDF-Export](markdown-pdf-export.md).

# Verwandte Dokumente

- [Bullet-Summary](bullet-summary.md)
- [Markdown/PDF-Export](markdown-pdf-export.md)
- [Richtlinie wissenschaftliches Paper](../guidelines/scientific-paper.md)
- [Clarity](../criteria/clarity.md), [Coverage](../criteria/coverage.md)
