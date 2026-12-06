---
type: Guideline
title: Richtlinie – technische Dokumentation
description: Wie technische Dokumentation zusammengefasst wird – Zweck, Voraussetzungen, zentrale Schritte, Konfiguration und Einschränkungen.
tags: [technik, dokumentation, handbuch, api, anleitung, docs, guideline]
status: draft
generated:
  by: "agent:claude-opus-5-5"
  at: "2026-12-06"
x-aae-relations:
  - {type: uses_format, target: ../formats/structured-summary.md}
  - {type: evaluated_by, target: ../criteria/clarity.md}
  - {type: see_also, target: scientific-paper.md}
  - {type: relates_to, target: ../glossary/extractive-summary.md}
---

# Ziel

Die Zusammenfassung technischer Dokumentation – Handbücher, API-Beschreibungen,
Installationsanleitungen – soll zeigen, **wofür etwas gedacht ist, was man braucht und wie
die wichtigsten Schritte aussehen**. Sie richtet sich an Leser, die entscheiden wollen, ob
und wie sie das System einsetzen.

# Struktur

Empfohlen ist die [strukturierte Summary](../formats/structured-summary.md):

1. **Zweck** – was das System oder die Komponente leistet.
2. **Voraussetzungen** – Versionen, Abhängigkeiten, Berechtigungen.
3. **Zentrale Schritte** – nummeriert, in der Reihenfolge der Dokumentation.
4. **Konfiguration** – wichtigste Parameter mit Standardwerten.
5. **Einschränkungen und bekannte Probleme**.

# Was unbedingt rein muss

- **Namen von Befehlen, Parametern, Dateien und Versionen exakt** – hier ist eine
  [extraktive](../glossary/extractive-summary.md) Übernahme besser als eine Umschreibung.
- Warnungen und Hinweise auf Datenverlust oder Sicherheitsrisiken.
- Unterschiede zwischen Versionen, falls die Dokumentation sie nennt.

# Typische Fehler

- Befehle oder Parameter „korrigieren“ oder ergänzen, die so nicht dokumentiert sind.
- Schritte in eine andere Reihenfolge bringen.
- Fachbegriffe ohne Erklärung lassen, obwohl die Zielgruppe sie nicht kennt – das schadet
  der [Clarity](../criteria/clarity.md).
- Codebeispiele unvollständig zitieren, sodass sie nicht mehr funktionieren.

# Verwandte Dokumente

- Ausgabeformat: [Strukturierte Summary](../formats/structured-summary.md).
- Wichtigstes Kriterium: [Clarity](../criteria/clarity.md).
- Ähnlich aufgebaut: [Richtlinie wissenschaftliches Paper](scientific-paper.md).
- Begriff: [Extraktive Zusammenfassung](../glossary/extractive-summary.md).
