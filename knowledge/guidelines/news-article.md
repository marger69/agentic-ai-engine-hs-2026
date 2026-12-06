---
type: Guideline
title: Richtlinie – News-Artikel
description: Wie ein Nachrichtenartikel zusammengefasst wird – die W-Fragen, Quellen und der Unterschied zwischen Fakt und Einschätzung.
tags: [news, nachrichten, artikel, journalismus, presse, guideline]
status: draft
generated:
  by: "agent:claude-opus-5-5"
  at: "2026-12-06"
x-aae-relations:
  - {type: uses_format, target: ../formats/tldr.md}
  - {type: evaluated_by, target: ../criteria/conciseness.md}
  - {type: evaluated_by, target: ../criteria/faithfulness.md}
  - {type: relates_to, target: ../glossary/abstractive-summary.md}
---

# Ziel

Die Zusammenfassung eines News-Artikels beantwortet die **W-Fragen**: Wer hat was, wann, wo,
wie und warum getan – und woher stammt die Information? Nachrichten sind oft schon knapp;
die Zusammenfassung muss deshalb besonders kurz sein.

# Struktur

Empfohlen ist ein [TL;DR](../formats/tldr.md) von ein bis drei Sätzen, bei längeren
Hintergrundartikeln ergänzt durch drei bis fünf Stichpunkte:

1. **Kernereignis** – was ist passiert?
2. **Beteiligte, Ort, Zeit**
3. **Ursache oder Anlass**, soweit der Artikel ihn nennt
4. **Quellen** – „laut Polizei“, „nach Angaben des Unternehmens“
5. **Ausblick**, falls der Artikel einen gibt

# Was unbedingt rein muss

- Die **Quelle jeder strittigen Aussage** („laut …“). Ohne sie wird eine Behauptung zur
  Tatsache.
- Zahlen und Daten genau wie im Artikel.
- Kennzeichnung, wenn etwas als unbestätigt oder vorläufig berichtet wird.

# Typische Fehler

- **Einschätzungen als Fakten** wiedergeben: Ein Zitat oder Kommentar wird zur
  Feststellung. Das verletzt [Faithfulness](../criteria/faithfulness.md).
- Zu lang: Eine Zusammenfassung, die kaum kürzer ist als der Artikel, verfehlt
  [Conciseness](../criteria/conciseness.md).
- Hintergrundwissen ergänzen, das nicht im Artikel steht.
- Den Ton verschärfen („Chaos“, „Skandal“), wo der Artikel sachlich bleibt.

Weil Nachrichten stark verdichtet werden, ist fast immer eine
[abstraktive Zusammenfassung](../glossary/abstractive-summary.md) nötig – mit besonderer
Sorgfalt bei der Wortwahl.

# Verwandte Dokumente

- Ausgabeformat: [TL;DR](../formats/tldr.md).
- Kriterien: [Conciseness](../criteria/conciseness.md), [Faithfulness](../criteria/faithfulness.md).
- Begriff: [Abstraktive Zusammenfassung](../glossary/abstractive-summary.md).
