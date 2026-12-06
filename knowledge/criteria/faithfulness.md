---
type: Criterion
title: Faithfulness (Treue zum Original)
description: Jede Aussage der Zusammenfassung muss vom Original gestützt sein; erfundene Fakten, Zahlen, Namen oder Ursachen sind Halluzinationen.
tags: [faithfulness, treue, kriterium, criterion, halluzination, critique]
status: draft
generated:
  by: "agent:claude-opus-5-5"
  at: "2026-12-06"
sources:
  - id: critique-prompt
    resource: https://github.com/marger69/agentic-ai-engine-hs-2026/blob/main/external_agents/critique_agent/prompt.py
    title: Instruction des Critique-Agents (LLM-as-a-Judge)
x-aae-relations:
  - {type: relates_to, target: ../glossary/hallucination.md}
  - {type: see_also, target: coverage.md}
  - {type: see_also, target: clarity.md}
---

# Definition

**Faithfulness** misst, ob jede Aussage der Zusammenfassung durch das Original gedeckt
ist.[^critique-prompt] Bewertet wird nur gegen das Original, nicht gegen Weltwissen: Auch
eine „richtige“ Information, die nicht im Original steht, senkt die Bewertung.

Faithfulness ist das **wichtigste Kriterium**. Der Critique-Agent bewertet auf einer Skala
von 1 (sehr schlecht) bis 10 (ausgezeichnet) und wendet zwei harte Regeln an:

- Eine einzige klare [Halluzination](../glossary/hallucination.md) begrenzt Faithfulness auf
  **höchstens 5**.
- Die Gesamtnote darf **höchstens Faithfulness + 2** sein. Eine Zusammenfassung wird nur
  akzeptiert, wenn die Gesamtnote mindestens 7 und Faithfulness mindestens 8 beträgt.

# Woran man Verstösse erkennt

- Zahlen, Daten, Namen oder Orte, die im Original fehlen oder anders lauten.
- Kausale Aussagen („wegen“, „führte zu“), wo das Original nur einen zeitlichen oder
  statistischen Zusammenhang nennt.
- Verstärkungen oder Abschwächungen („deutlich“, „nur leicht“) ohne Grundlage.
- Meinungen oder Bewertungen, die als Fakten erscheinen.

# Beispiel

Original: „Am Montag fielen in Bern 40 mm Regen. Die Aare stieg um 30 cm, blieb aber unter
der Warnstufe.“

- **Gut (10):** „In Bern fielen am Montag 40 mm Regen; die Aare stieg um 30 cm, blieb aber
  unter der Warnstufe.“
- **Schlecht (≤ 5):** „Starkregen von 40 mm liess die Aare in Bern über die Ufer treten.“ –
  Das Überschwemmen ist erfunden und widerspricht dem Original.
- **Grenzfall (7):** „Wegen 40 mm Regen stieg die Aare um 30 cm.“ – Der kausale
  Zusammenhang ist plausibel, steht aber so nicht im Original.

# Verwandte Dokumente

- Begriff: [Halluzination](../glossary/hallucination.md).
- Weitere Kriterien: [Coverage](coverage.md) und [Clarity](clarity.md).

[^critique-prompt]: Instruction des Critique-Agents, Abschnitt TASK.
