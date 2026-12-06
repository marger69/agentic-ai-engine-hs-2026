---
type: GlossaryTerm
title: Extraktive Zusammenfassung
description: Zusammenfassung, die aus wörtlich übernommenen Sätzen oder Satzteilen des Originals besteht.
tags: [extraktiv, extractive, verfahren, glossar, glossary]
status: draft
generated:
  by: "agent:claude-opus-5-5"
  at: "2026-12-06"
x-aae-relations:
  - {type: contrasts_with, target: abstractive-summary.md}
  - {type: relates_to, target: ../criteria/faithfulness.md}
  - {type: relates_to, target: ../guidelines/technical-documentation.md}
---

# Definition

Eine **extraktive Zusammenfassung** wählt die wichtigsten Sätze oder Satzteile des Originals
aus und übernimmt sie **wörtlich**. Es wird nichts neu formuliert; die Leistung liegt in der
Auswahl und Reihenfolge.

Klassische Verfahren bewerten dazu jeden Satz, zum Beispiel nach Position im Text,
Häufigkeit wichtiger Wörter oder Ähnlichkeit zu anderen Sätzen, und übernehmen die
bestbewerteten.

# Stärken und Schwächen

| Stärken | Schwächen |
|---|---|
| hohe Treue: keine neuen Aussagen, kaum [Halluzinationen](hallucination.md) | holprig: Sätze passen nicht immer zusammen |
| exakte Fachbegriffe, Zahlen und Befehle | Bezüge brechen („dies“, „sie“ ohne Vorgänger) |
| leicht nachprüfbar | kaum Verdichtung, oft länger als nötig |

Wegen der hohen Treue schneidet eine extraktive Zusammenfassung bei
[Faithfulness](../criteria/faithfulness.md) meist gut ab, bei Conciseness und Clarity
dagegen oft schwächer.

# Wann extraktiv sinnvoll ist

- Bei **technischer Dokumentation**, wo Befehle, Parameter und Versionsnummern exakt bleiben
  müssen – siehe [Richtlinie technische Dokumentation](../guidelines/technical-documentation.md).
- Bei Zitaten, Vertragsklauseln und Definitionen, deren Wortlaut zählt.

# Gegenbegriff

Das Gegenstück ist die [abstraktive Zusammenfassung](abstractive-summary.md), die den Inhalt
in eigenen Worten neu formuliert. Moderne Sprachmodelle arbeiten meist abstraktiv, können
aber angewiesen werden, Schlüsselstellen wörtlich zu übernehmen – eine **hybride** Form.

# Verwandte Dokumente

- Gegenbegriff: [Abstraktive Zusammenfassung](abstractive-summary.md)
- Kriterium: [Faithfulness](../criteria/faithfulness.md)
- Anwendung: [Richtlinie technische Dokumentation](../guidelines/technical-documentation.md)
- Risiko beim Gegenteil: [Halluzination](hallucination.md)
