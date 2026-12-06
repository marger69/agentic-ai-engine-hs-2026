---
type: Guideline
title: Richtlinie – Vertrag und AGB
description: Wie Verträge und Allgemeine Geschäftsbedingungen zusammengefasst werden – Parteien, Pflichten, Fristen, Kosten, Risiken.
tags: [vertrag, agb, contract, terms, recht, guideline]
status: draft
generated:
  by: "agent:claude-opus-5-5"
  at: "2026-12-06"
x-aae-relations:
  - {type: uses_format, target: ../formats/structured-summary.md}
  - {type: evaluated_by, target: ../criteria/faithfulness.md}
  - {type: evaluated_by, target: ../criteria/coverage.md}
  - {type: relates_to, target: ../glossary/hallucination.md}
---

# Ziel

Die Zusammenfassung eines Vertrags oder von AGB soll zeigen, **wer sich wozu verpflichtet,
was es kostet, wie lange es gilt und wie man wieder herauskommt**. Sie ist eine Lesehilfe
und **keine Rechtsberatung**; das muss am Ende der Zusammenfassung stehen.

# Struktur

Empfohlen ist die [strukturierte Summary](../formats/structured-summary.md):

1. **Vertragsparteien und Gegenstand**
2. **Pflichten** je Partei (Leistung, Zahlung, Mitwirkung)
3. **Kosten** – Preise, Gebühren, Preisanpassungsklauseln
4. **Laufzeit und Kündigung** – Mindestlaufzeit, Fristen, automatische Verlängerung
5. **Haftung und Gewährleistung**
6. **Auffällige Klauseln** – z. B. Datenweitergabe, Gerichtsstand, einseitige Änderungsrechte
7. Hinweis: „Diese Zusammenfassung ersetzt keine rechtliche Prüfung.“

# Was unbedingt rein muss

- Alle **Fristen und Beträge** genau wie im Text, mit Klausel- oder Paragrafennummer.
- Klauseln, die den Leser benachteiligen können (Verlängerung, Vertragsstrafen,
  Haftungsausschlüsse).
- Unklare oder widersprüchliche Stellen ausdrücklich als unklar benennen.

# Typische Fehler

- **Fristen weglassen** – bei Verträgen ist das ein schwerer Mangel bei
  [Coverage](../criteria/coverage.md).
- **Rechtliche Wertungen erfinden** („diese Klausel ist unwirksam“), die nicht im Text
  stehen. Das ist eine [Halluzination](../glossary/hallucination.md) und verletzt
  [Faithfulness](../criteria/faithfulness.md).
- Juristische Begriffe ungenau vereinfachen, sodass sich die Bedeutung ändert.
- Den Hinweis auf fehlende Rechtsberatung vergessen.

# Verwandte Dokumente

- Ausgabeformat: [Strukturierte Summary](../formats/structured-summary.md).
- Kriterien: [Faithfulness](../criteria/faithfulness.md) und [Coverage](../criteria/coverage.md).
- Begriff: [Halluzination](../glossary/hallucination.md).
