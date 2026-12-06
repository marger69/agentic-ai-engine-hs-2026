---
type: Guideline
title: Richtlinie – wissenschaftliches Paper
description: Wie ein wissenschaftliches Paper zusammengefasst wird – Fragestellung, Methode, Ergebnisse, Grenzen.
tags: [paper, wissenschaft, studie, research, guideline]
status: draft
generated:
  by: "agent:claude-opus-5-5"
  at: "2026-12-06"
x-aae-relations:
  - {type: uses_format, target: ../formats/structured-summary.md}
  - {type: evaluated_by, target: ../criteria/faithfulness.md}
  - {type: relates_to, target: ../glossary/abstract.md}
  - {type: see_also, target: technical-documentation.md}
---

# Ziel

Die Zusammenfassung eines wissenschaftlichen Papers soll einer fachkundigen Leserin in
kurzer Zeit zeigen, **welche Frage untersucht wurde, wie, mit welchem Ergebnis und mit
welchen Einschränkungen**. Sie ersetzt nicht das Lesen des Papers, hilft aber zu
entscheiden, ob sich das Lesen lohnt.

# Struktur

Empfohlen ist die [strukturierte Summary](../formats/structured-summary.md) mit diesen
Abschnitten:

1. **Fragestellung** – Problem und Forschungsfrage in ein bis zwei Sätzen.
2. **Methode** – Studiendesign, Daten, Stichprobe, wichtigste Verfahren.
3. **Ergebnisse** – die zentralen Befunde mit den Zahlen, die das Paper selbst nennt.
4. **Grenzen** – Einschränkungen, die die Autorinnen und Autoren angeben.
5. **Bedeutung** – Schlussfolgerung der Autoren, klar als deren Aussage gekennzeichnet.

# Was unbedingt rein muss

- Stichprobengrösse und Studiendesign, falls angegeben.
- Effektgrössen, Konfidenzintervalle oder p-Werte nur so, wie sie im Text stehen.
- Unterschied zwischen Korrelation und Kausalität, wie ihn das Paper formuliert.
- Die von den Autoren genannten Limitationen.

# Typische Fehler

- **Überzeichnen:** Aus „kann mit X zusammenhängen“ wird „X verursacht“. Das verletzt
  [Faithfulness](../criteria/faithfulness.md).
- **Abstract abschreiben:** Das [Abstract](../glossary/abstract.md) ist bereits eine
  Zusammenfassung der Autoren; eine gute Summary ergänzt Methode und Grenzen, die dort oft
  fehlen.
- **Zahlen erfinden oder runden**, die so nicht im Paper stehen.
- **Eigene Bewertung** einmischen, ohne sie als solche zu kennzeichnen.

# Verwandte Dokumente

- Ausgabeformat: [Strukturierte Summary](../formats/structured-summary.md).
- Wichtigstes Kriterium: [Faithfulness](../criteria/faithfulness.md).
- Begriff: [Abstract](../glossary/abstract.md).
- Ähnlich aufgebaut: [Richtlinie technische Dokumentation](technical-documentation.md).
