# Wissensbasis (OKF v0.3) – Konventionen

Diese Datei hat kein `type` im Frontmatter und ist deshalb laut OKF v0.3 (§3.2) kein Konzept.
Sie beschreibt die **eigenen Konventionen** dieses Projekts, die über die Spezifikation
hinausgehen. Die Spezifikation selbst ist in `docs/okf_overview.md` zusammengefasst.

## Gemäss Spezifikation

- Konzept-ID = Pfad ohne `.md`, z. B. `guidelines/scientific-paper`. Kein `id`-Feld.
- Pflichtfeld nur `type`; dazu immer `title`, `description`, `tags`.
- Herkunft: `generated: {by, at}`; nach menschlicher Durchsicht `verified: [{by: "human:<kürzel>", at}]`
  und `status: stable`.
- Links: normale, relative Markdown-Links im Text. Index pro Verzeichnis in `index.md`,
  Änderungen in `log.md`.

## Eigene Konventionen (nicht Teil der Spezifikation)

1. **Typisierte Beziehungen** im Erweiterungsschlüssel `x-aae-relations` (Präfix nach §4.1:
   `x-<producer>-<name>`, Producer `aae` = agentic-ai-engine):

   ```yaml
   x-aae-relations:
     - {type: uses_format, target: ../formats/structured-summary.md}
   ```

   Jedes `target` muss **auch im Text verlinkt** sein, damit andere OKF-Werkzeuge dieselbe
   Beziehung sehen. Links im Text ohne Eintrag gelten als Typ `links_to`.
2. **Beziehungstypen:**

   | Typ | Bedeutung |
   |---|---|
   | `uses_format` | Richtlinie → empfohlenes Ausgabeformat |
   | `evaluated_by` | Richtlinie oder Format → besonders wichtiges Bewertungskriterium |
   | `relates_to` | inhaltlich verwandt |
   | `see_also` | weiterführend |
   | `example_of` | ist ein Beispiel bzw. eine Ausprägung von |
   | `contrasts_with` | Gegenbegriff |

3. **`type`-Werte:** `Guideline`, `Criterion`, `GlossaryTerm`, `OutputFormat`.
4. **Version:** keine Versionsnummer pro Dokument; massgeblich sind Git und `generated.at`
   (letzte inhaltliche Änderung) sowie `status`.
5. **Sprache:** Inhalte Deutsch, `type`-Werte und Tags Englisch/Deutsch gemischt nach Bedarf.

## Neues Dokument hinzufügen

1. Datei im passenden Verzeichnis anlegen, Frontmatter wie in den bestehenden Dateien.
2. Eintrag im `index.md` des Verzeichnisses ergänzen (`* [Titel](datei.md) - Beschreibung`).
3. Eintrag in `log.md` (neueste zuerst).
4. Validieren: `python -m okf.validate knowledge/`
