---
type: GlossaryTerm
title: Abstraktive Zusammenfassung
description: Zusammenfassung, die den Inhalt des Originals in eigenen, neuen Formulierungen verdichtet.
tags: [abstraktiv, abstractive, verfahren, llm, glossar, glossary]
status: draft
generated:
  by: "agent:claude-opus-5-5"
  at: "2026-12-06"
x-aae-relations:
  - {type: contrasts_with, target: extractive-summary.md}
  - {type: relates_to, target: hallucination.md}
  - {type: relates_to, target: ../guidelines/news-article.md}
---

# Definition

Eine **abstraktive Zusammenfassung** formuliert den Inhalt des Originals **neu**: Sie fasst
mehrere Aussagen in einem Satz zusammen, ersetzt Details durch Oberbegriffe und ordnet die
Informationen um. Die Sätze der Zusammenfassung stehen so in der Regel nicht im Original.

Grosse Sprachmodelle wie Gemini arbeiten von Natur aus abstraktiv. Der Summarizer in diesem
Projekt erzeugt deshalb abstraktive Zusammenfassungen.

# Stärken und Schwächen

| Stärken | Schwächen |
|---|---|
| starke Verdichtung, gut lesbar | Risiko von [Halluzinationen](hallucination.md) |
| flüssige, zusammenhängende Sätze | Bedeutung kann sich beim Umformulieren verschieben |
| Länge und Stil frei wählbar | schwerer zu überprüfen als wörtliche Auszüge |

# Unterschied zur extraktiven Zusammenfassung

Der Kernunterschied: Die [extraktive Zusammenfassung](extractive-summary.md) **wählt aus**,
die abstraktive **schreibt neu**. Extraktiv ist treuer und leichter nachprüfbar, abstraktiv
ist kürzer und besser lesbar. Beispiel zum Satz „Die Aare stieg am Montag um 30 cm, blieb
aber unter der Warnstufe“:

- extraktiv: „Die Aare stieg am Montag um 30 cm, blieb aber unter der Warnstufe.“
- abstraktiv: „Die Aare stieg leicht, ohne die Warnstufe zu erreichen.“

Die abstraktive Fassung ist kürzer, verliert aber die Zahl – ob das zulässig ist, hängt von
der Richtlinie ab.

# Wie man das Risiko senkt

- Zahlen, Namen und Daten aus dem Original übernehmen, nicht umschreiben.
- Kausale und wertende Wörter nur verwenden, wenn das Original sie stützt.
- Die Zusammenfassung von einem unabhängigen Prüfer bewerten lassen – in diesem Projekt der
  Critique-Agent.

Bei Nachrichten ist abstraktives Zusammenfassen fast immer nötig, siehe
[Richtlinie News-Artikel](../guidelines/news-article.md).

# Verwandte Dokumente

- Gegenbegriff: [Extraktive Zusammenfassung](extractive-summary.md)
- Risiko: [Halluzination](hallucination.md)
- Anwendung: [Richtlinie News-Artikel](../guidelines/news-article.md)
