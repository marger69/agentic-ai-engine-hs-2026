---
type: OutputFormat
title: Format – Bullet-Summary
description: Zusammenfassung als kurze Aufzählung von 3 bis 7 Punkten, je ein Gedanke pro Punkt.
tags: [bullet, aufzählung, liste, format, output-format]
status: draft
generated:
  by: "agent:claude-opus-5-5"
  at: "2026-12-06"
x-aae-relations:
  - {type: evaluated_by, target: ../criteria/coverage.md}
  - {type: evaluated_by, target: ../criteria/clarity.md}
  - {type: relates_to, target: ../guidelines/meeting-minutes.md}
  - {type: see_also, target: structured-summary.md}
---

# Zweck

Die **Bullet-Summary** fasst einen Text als kurze Aufzählung zusammen. Sie eignet sich, wenn
Leser den Inhalt in wenigen Sekunden überfliegen wollen und die Punkte weitgehend
unabhängig voneinander sind – etwa Entscheidungen, Aufgaben oder Ergebnisse.

# Regeln

1. **3 bis 7 Punkte.** Weniger wirkt dürftig, mehr ist keine Zusammenfassung mehr.
2. **Ein Gedanke pro Punkt**, höchstens zwei Zeilen.
3. **Wichtigstes zuerst.** Die Reihenfolge folgt der Bedeutung, nicht dem Original.
4. **Gleiche Satzform** in allen Punkten, zum Beispiel immer ein vollständiger Satz oder immer
   ein Stichwort mit Doppelpunkt.
5. **Keine Verschachtelung** über eine Ebene hinaus.
6. Zahlen, Namen, Termine und Verantwortliche wörtlich aus dem Original.

# Beispiel

Original: ein Protokoll einer Projektsitzung mit vier Traktanden.

```markdown
- Go-Live wird auf den 15. März verschoben (Entscheid Lenkungsausschuss).
- Budget bleibt unverändert; Mehraufwand wird intern aufgefangen.
- Aufgabe: A. Keller klärt bis 20. Februar die Lizenzfrage.
- Offen: Ob das Reporting-Modul in die erste Version kommt.
```

# Wann nicht

- Wenn Zusammenhänge wichtig sind (Ursache → Wirkung, Argumentation), verliert eine
  Aufzählung die Logik. Dann ist die [strukturierte Summary](structured-summary.md) besser.
- Wenn die Leserin nur eine Kernaussage braucht, reicht ein TL;DR.

# Bewertung

Bullet-Summaries werden vor allem über [Coverage](../criteria/coverage.md) (fehlen wichtige
Punkte?) und [Clarity](../criteria/clarity.md) (ist jeder Punkt ohne Original verständlich?)
bewertet. Die [Richtlinie Meeting-Protokoll](../guidelines/meeting-minutes.md) verwendet
dieses Format als Standard.

# Verwandte Dokumente

- [Strukturierte Summary](structured-summary.md)
- [Coverage](../criteria/coverage.md), [Clarity](../criteria/clarity.md)
- [Richtlinie Meeting-Protokoll](../guidelines/meeting-minutes.md)
