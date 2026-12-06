---
type: GlossaryTerm
title: Halluzination
description: Aussage eines Sprachmodells, die im Original nicht belegt ist – erfundene Fakten, Zahlen, Namen oder Zusammenhänge.
tags: [halluzination, hallucination, llm, fehler, faithfulness, glossar, glossary]
status: draft
generated:
  by: "agent:claude-opus-5-5"
  at: "2026-12-06"
x-aae-relations:
  - {type: relates_to, target: ../criteria/faithfulness.md}
  - {type: relates_to, target: abstractive-summary.md}
  - {type: see_also, target: ../guidelines/contract-terms.md}
---

# Definition

Eine **Halluzination** ist eine Aussage eines Sprachmodells, die **nicht durch die Quelle
gedeckt** ist, aber überzeugend formuliert wird. Beim Zusammenfassen heisst das: Die
Zusammenfassung enthält etwas, das im Original nicht steht oder ihm widerspricht.

Halluzinationen entstehen, weil ein Sprachmodell wahrscheinliche Fortsetzungen erzeugt, nicht
geprüfte Fakten. Besonders anfällig ist das [abstraktive Zusammenfassen](abstractive-summary.md),
weil dabei neu formuliert wird.

# Typische Formen

| Form | Beispiel |
|---|---|
| erfundene Zahl | „rund 50 mm Regen“, wo das Original 40 mm nennt |
| erfundener Name oder Ort | eine Person, die im Original nicht vorkommt |
| erfundene Ursache | „wegen des Regens“, wo das Original keine Ursache nennt |
| Weltwissen statt Quelle | eine Information, die zwar stimmt, aber nicht im Original steht |
| Bewertung | „ein Erfolg“, wo das Original neutral berichtet |
| Widerspruch | „trat über die Ufer“, wo das Original „blieb unter der Warnstufe“ sagt |

# Folgen für die Bewertung

Der Critique-Agent bewertet Halluzinationen über das Kriterium
[Faithfulness](../criteria/faithfulness.md): Eine einzige klare Halluzination begrenzt
Faithfulness auf höchstens 5, und die Gesamtnote darf Faithfulness nur um 2 Punkte
übersteigen. Eine Zusammenfassung mit Halluzination wird deshalb nie akzeptiert.

Bei Verträgen sind Halluzinationen besonders heikel, weil sie zu falschen Entscheidungen
führen können – siehe [Richtlinie Vertrag und AGB](../guidelines/contract-terms.md).

# Gegenmassnahmen

- Klare Anweisung, nur das Original zu verwenden und Unklares als unklar zu kennzeichnen.
- Zahlen, Namen und Daten wörtlich übernehmen.
- Unabhängige Prüfung durch einen zweiten Agenten (LLM-as-a-Judge) mit Überarbeitung.
- Bei kritischen Inhalten: menschliche Kontrolle.

# Verwandte Dokumente

- Kriterium: [Faithfulness](../criteria/faithfulness.md)
- Ursache: [Abstraktive Zusammenfassung](abstractive-summary.md)
- Hohes Risiko: [Richtlinie Vertrag und AGB](../guidelines/contract-terms.md)
