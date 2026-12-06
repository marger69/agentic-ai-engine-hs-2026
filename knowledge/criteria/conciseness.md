---
type: Criterion
title: Conciseness (Prägnanz)
description: Die Zusammenfassung ist kurz, ohne Wiederholungen und Füllwörter, und ihre Länge passt zum Original.
tags: [conciseness, prägnanz, kürze, länge, kriterium, criterion, critique]
status: draft
generated:
  by: "agent:claude-opus-5-5"
  at: "2026-12-06"
sources:
  - id: critique-prompt
    resource: https://github.com/marger69/agentic-ai-engine-hs-2026/blob/main/external_agents/critique_agent/prompt.py
    title: Instruction des Critique-Agents (LLM-as-a-Judge)
x-aae-relations:
  - {type: contrasts_with, target: coverage.md}
  - {type: relates_to, target: ../formats/tldr.md}
  - {type: see_also, target: clarity.md}
---

# Definition

**Conciseness** misst, ob die Zusammenfassung **ohne Wiederholungen und Füllwörter**
auskommt und eine **angemessene Länge** für das Original hat.[^critique-prompt] Skala 1 bis
10.

Als Faustregel für die Länge, sofern der Nutzer nichts anderes verlangt:

| Original | Zusammenfassung |
|---|---|
| bis ca. 500 Wörter | 1–3 Sätze oder ein [TL;DR](../formats/tldr.md) |
| 500–3000 Wörter | 5–10 Stichpunkte oder ein kurzer Absatz |
| längere Dokumente | strukturierte Summary, ca. 5–10 % der Länge |

Eine Längenvorgabe des Nutzers hat Vorrang vor dieser Tabelle.

# Woran man Mängel erkennt

- Einleitungen wie „In diesem Text geht es darum, dass …“.
- Dieselbe Aussage zweimal in anderen Worten.
- Füllwörter und Floskeln („grundsätzlich“, „im Prinzip“, „es ist wichtig zu erwähnen“).
- Eine Zusammenfassung, die fast so lang ist wie das Original.

# Beispiel

- **Schlecht (4):** „Der vorliegende Bericht befasst sich mit dem Thema Regen. Es wird
  berichtet, dass es in Bern am Montag geregnet hat, und zwar 40 mm. Diese Regenmenge von
  40 mm fiel am Montag.“
- **Gut (9):** „In Bern fielen am Montag 40 mm Regen.“

Kürzer ist aber nicht immer besser: Wer Kernaussagen streicht, verliert bei
[Coverage](coverage.md).

# Verwandte Dokumente

- Gegenspieler: [Coverage](coverage.md).
- Kürzestes Format: [TL;DR](../formats/tldr.md).
- Verwandt: [Clarity](clarity.md).

[^critique-prompt]: Instruction des Critique-Agents, Abschnitt TASK.
