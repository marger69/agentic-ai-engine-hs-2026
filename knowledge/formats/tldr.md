---
type: OutputFormat
title: Format – TL;DR
description: Ultrakurze Zusammenfassung in ein bis zwei Sätzen, die nur die Kernaussage enthält.
tags: [tldr, kurz, kernaussage, format, output-format]
status: draft
generated:
  by: "agent:claude-opus-5-5"
  at: "2026-12-06"
x-aae-relations:
  - {type: example_of, target: ../glossary/abstractive-summary.md}
  - {type: evaluated_by, target: ../criteria/conciseness.md}
  - {type: evaluated_by, target: ../criteria/faithfulness.md}
  - {type: relates_to, target: ../guidelines/news-article.md}
---

# Zweck

**TL;DR** („too long; didn't read“) ist die kürzeste Form einer Zusammenfassung: ein, höchstens
zwei Sätze mit der **Kernaussage**. Es beantwortet die Frage „Worum geht es, und was ist das
Wichtigste?“ und ist ein typisches Beispiel einer
[abstraktiven Zusammenfassung](../glossary/abstractive-summary.md), weil die Kernaussage fast
immer neu formuliert werden muss.

# Regeln

1. **Maximal zwei Sätze**, besser einer; als Richtwert unter 40 Wörtern.
2. **Wer/Was + wichtigstes Ergebnis.** Hintergrund und Begründung fallen weg.
3. **Eine Zahl nur, wenn sie die Aussage trägt** – dann wörtlich aus dem Original.
4. **Keine Wertung**, die das Original nicht enthält.
5. Mit „TL;DR:“ beginnen, wenn das TL;DR einer längeren Zusammenfassung vorangestellt wird.

# Beispiele

Original: ein News-Artikel über eine Gemeindeabstimmung zu einem neuen Schulhaus.

- gut: „TL;DR: Die Stimmberechtigten von Musterdorf haben den Kredit von 12 Mio. Franken für
  das neue Schulhaus mit 61 % angenommen.“
- schlecht: „TL;DR: Musterdorf setzt ein starkes Zeichen für Bildung.“ – wertend, ohne
  Ergebnis, ohne Zahl.

# Wann nicht

- Bei Verträgen und technischer Dokumentation: Ein TL;DR lässt zu viel weg und kann
  gefährlich vereinfachen. Höchstens als Einleitung vor einer ausführlichen Zusammenfassung.

# Bewertung

Ein TL;DR wird vor allem über [Conciseness](../criteria/conciseness.md) bewertet. Weil so
stark verdichtet wird, ist das Risiko einer Bedeutungsverschiebung hoch; deshalb zählt
[Faithfulness](../criteria/faithfulness.md) ebenso. Die
[Richtlinie News-Artikel](../guidelines/news-article.md) nutzt das TL;DR als Standard.

# Verwandte Dokumente

- [Abstraktive Zusammenfassung](../glossary/abstractive-summary.md)
- [Conciseness](../criteria/conciseness.md), [Faithfulness](../criteria/faithfulness.md)
- [Richtlinie News-Artikel](../guidelines/news-article.md)
