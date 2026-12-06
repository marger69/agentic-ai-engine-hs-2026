---
type: Criterion
title: Coverage (Abdeckung)
description: Die Kernaussagen des Originals sind in der Zusammenfassung enthalten; Nebensächliches darf fehlen.
tags: [coverage, abdeckung, vollständigkeit, kriterium, criterion, critique]
status: draft
generated:
  by: "agent:claude-opus-5-5"
  at: "2026-12-06"
sources:
  - id: critique-prompt
    resource: https://github.com/marger69/agentic-ai-engine-hs-2026/blob/main/external_agents/critique_agent/prompt.py
    title: Instruction des Critique-Agents (LLM-as-a-Judge)
x-aae-relations:
  - {type: contrasts_with, target: conciseness.md}
  - {type: see_also, target: faithfulness.md}
  - {type: relates_to, target: ../guidelines/meeting-minutes.md}
---

# Definition

**Coverage** misst, ob die **Kernaussagen** des Originals in der Zusammenfassung
vorkommen.[^critique-prompt] Kleinere Details dürfen fehlen. Bewertet wird auf einer Skala
von 1 bis 10.

Was eine Kernaussage ist, hängt vom Dokumenttyp ab. Die Richtlinien legen das fest, zum
Beispiel:

- beim [Meeting-Protokoll](../guidelines/meeting-minutes.md) alle Entscheidungen und
  Aufgaben,
- beim Vertrag alle Fristen, Kosten und Kündigungsregeln,
- beim Paper Fragestellung, Methode, Ergebnisse und Grenzen.

# Spannungsfeld mit Conciseness

Coverage und [Conciseness](conciseness.md) ziehen in entgegengesetzte Richtungen: Je mehr
abgedeckt wird, desto länger wird die Zusammenfassung. Die Lösung ist Priorisierung, nicht
Vollständigkeit: erst alle Kernaussagen, dann – nur wenn Platz bleibt – wichtige Details.

# Woran man Mängel erkennt

- Eine zentrale Aussage, ein Ergebnis oder eine Entscheidung fehlt.
- Nur der Anfang des Originals ist zusammengefasst, der Schluss fehlt.
- Einschränkungen oder Gegenargumente fehlen, sodass das Bild einseitig wird.

# Beispiel

Original: „Das Team beschliesst den Umzug auf Server B. Anna migriert die Datenbank bis
Freitag. Offen bleibt das Budget für neue Lizenzen.“

- **Gut (9–10):** „Entscheidung: Umzug auf Server B. Aufgabe: Anna migriert die Datenbank
  bis Freitag. Offen: Lizenzbudget.“
- **Schlecht (4):** „Das Team plant einen Serverumzug.“ – Entscheidung abgeschwächt, Aufgabe
  und offener Punkt fehlen.

# Verwandte Dokumente

- Gegenspieler: [Conciseness](conciseness.md).
- Wichtiger als Coverage: [Faithfulness](faithfulness.md).
- Typbeispiel: [Richtlinie Meeting-Protokoll](../guidelines/meeting-minutes.md).

[^critique-prompt]: Instruction des Critique-Agents, Abschnitt TASK.
