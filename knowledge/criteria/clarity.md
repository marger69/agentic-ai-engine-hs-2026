---
type: Criterion
title: Clarity (Klarheit)
description: Die Zusammenfassung ist in klarer Sprache geschrieben, logisch geordnet und leicht zu lesen.
tags: [clarity, klarheit, verständlichkeit, struktur, kriterium, criterion, critique]
status: draft
generated:
  by: "agent:claude-opus-5-5"
  at: "2026-12-06"
sources:
  - id: critique-prompt
    resource: https://github.com/marger69/agentic-ai-engine-hs-2026/blob/main/external_agents/critique_agent/prompt.py
    title: Instruction des Critique-Agents (LLM-as-a-Judge)
x-aae-relations:
  - {type: relates_to, target: ../formats/structured-summary.md}
  - {type: see_also, target: conciseness.md}
  - {type: see_also, target: faithfulness.md}
---

# Definition

**Clarity** misst, ob die Zusammenfassung **klar formuliert, logisch geordnet und leicht zu
lesen** ist.[^critique-prompt] Skala 1 bis 10.

Klar ist eine Zusammenfassung, wenn eine Leserin ohne das Original versteht, was gemeint
ist. Dazu gehören:

- kurze Sätze mit einer Aussage pro Satz,
- eine erkennbare Ordnung (chronologisch, nach Wichtigkeit oder nach festen Abschnitten),
- Fachbegriffe, die entweder bekannt sind oder kurz erklärt werden,
- eindeutige Bezüge – „sie“, „dies“ und „das Projekt“ müssen klar zuzuordnen sein.

Bei längeren Texten hilft eine [strukturierte Summary](../formats/structured-summary.md)
mit Zwischenüberschriften.

# Woran man Mängel erkennt

- Schachtelsätze mit mehreren Nebensätzen.
- Sprünge zwischen Themen ohne Übergang.
- Abkürzungen ohne Erklärung.
- Unklare Pronomen, sodass offen bleibt, wer was getan hat.

# Beispiel

- **Schlecht (5):** „Nachdem die, wie bereits im Vorjahr, durch die Abteilung, die dafür
  zuständig ist, erhobenen Zahlen vorlagen, wurde entschieden, dass es angepasst wird.“
- **Gut (9):** „Die Fachabteilung hat die Zahlen erhoben. Danach wurde das Budget
  angepasst.“

Klarheit darf nicht auf Kosten der Treue gehen: Vereinfachen ja, aber ohne die Aussage zu
verändern ([Faithfulness](faithfulness.md)). Und klar heisst nicht lang – siehe
[Conciseness](conciseness.md).

# Verwandte Dokumente

- Hilfreiches Format: [Strukturierte Summary](../formats/structured-summary.md).
- Verwandt: [Conciseness](conciseness.md), [Faithfulness](faithfulness.md).

[^critique-prompt]: Instruction des Critique-Agents, Abschnitt TASK.
