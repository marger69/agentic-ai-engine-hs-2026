# OKF (Open Knowledge Format) – Kurzübersicht

Grundlage: **OKF v0.3**, `SPEC.md` in
[open-knowledge-format/open-knowledge-format](https://github.com/open-knowledge-format/open-knowledge-format)
(gelesen am 2026-12-06; kein Datum im Dokument). Die v0.2 im Repo
`GoogleCloudPlatform/open-knowledge-format` ist als veraltet markiert. Vor 1.0 darf jede
Minor-Version brechende Änderungen enthalten.

## Bundle und Dateien

- Ein **Bundle** ist ein Verzeichnis (empfohlen: Git-Repo) mit Markdown-Dateien; die
  Verzeichnisstruktur ist frei.
- **Konzept** = eine `.md`-Datei mit YAML-Frontmatter (`---`), dessen `type` nicht leer ist.
  `.md` ohne `type` (z. B. `README.md`) wird übersprungen; Pfade mit `.` am Anfang sind
  ausgeschlossen; andere Dateien sind Assets.
- **Konzept-ID = Pfad im Bundle ohne `.md`**, z. B. `guidelines/scientific-paper`. Es gibt
  **kein `id`-Feld**.
- Reservierte Dateinamen: `index.md` und `log.md` – nie Konzepte.

## Frontmatter (YAML 1.2 core schema, keine doppelten Schlüssel)

| Feld | Status | Inhalt |
|---|---|---|
| `type` | **Pflicht** | kurzer String, frei wählbar (kein Register) |
| `title`, `description`, `tags`, `resource` | empfohlen | Anzeigename, ein Satz, Liste, kanonische URI |
| `sources` | optional | Liste, je Eintrag Pflicht `resource`; dazu `id`, `title`, `author`, … |
| `generated` | optional | `{by, at}`; `at` = letzte inhaltliche Änderung |
| `verified` | optional | Liste von `{by, at}`; zählt nur, wenn `at >= generated.at` |
| `status` | optional | `draft` \| `stable` \| `deprecated` (fehlt → `stable`); `superseded_by` |
| `stale_after` | optional | Zeitpunkt, ab dem das Konzept veraltet ist |

- Zeitwerte: RFC 3339, Datum mit Zeitzone oder nur Datum (`2026-12-06`).
- Akteure: `human:<id>`, `team:<id>`, `process:<id>`; andere Schemata gelten als nicht-menschlich.
  Vertrauensstufe aus `verified`: unverified / machine-confirmed / human-reviewed.
- **Erweiterungen** sind überall erlaubt; eigene Schlüssel **sollen** `x-<producer>-<name>` heissen.

## Links

- Nur **normale Markdown-Links** im Text: `[Titel](../criteria/faithfulness.md)`.
  `[[Wikilinks]]` sind keine Links.
- Pfad mit `/` am Anfang → ab Bundle-Wurzel; sonst relativ zum Verzeichnis der Datei.
  Gross-/Kleinschreibung zählt, Leerzeichen prozentkodiert.
- Ein Link bedeutet „steht in Beziehung“; **die Art der Beziehung steht im umgebenden Text**.
  Typisierte Beziehungen sind ausdrücklich **zurückgestellt** (§12.2: bis dahin Links,
  Pfadfelder und Erweiterungsschlüssel verwenden).
- Konsumenten **müssen kaputte Links tolerieren**.

## index.md und log.md

- `index.md` darf in jedem Verzeichnis liegen (progressive Disclosure). Body: Abschnitte
  `# Überschrift`, darunter `* [Titel](pfad) - Beschreibung` (Beschreibung aus dem Frontmatter).
  Nur das `index.md` der Wurzel darf Frontmatter haben: `okf_version`, `title`,
  `description`, `license`. Fehlt ein Index, darf der Konsument ihn erzeugen.
- `log.md`: kein Frontmatter, Überschriften `YYYY-MM-DD`, neueste zuerst.

## Konformität

Pflicht ist nur: Frontmatter ist ein YAML-Mapping; reservierte Dateien folgen dem Format.
Konsumenten dürfen ein Bundle **nicht ablehnen** wegen fehlender optionaler Felder,
unbekannter `type`-Werte, unbekannter Schlüssel, kaputter Links oder fehlendem `index.md`.
Leere Werte (null, `""`, `[]`) gelten als fehlend. Einen offiziellen Validator oder ein
Python-Paket nennt die Spezifikation nicht.

## Abweichungen zur Vorlesung (Folie 123)

| Folie | Spezifikation v0.3 |
|---|---|
| „semantische Links“ | Links sind untypisiert; die Beziehung steht im Fliesstext. Typen nur per Erweiterung. |
| ID im Frontmatter (Aufgabe) | keine `id`; ID = Pfad ohne `.md` |
| Quelle/Autor, Version | `sources`, `generated`/`verified` (Akteure); keine Versionsnummer pro Konzept – versioniert wird über Git und `generated.at` |
| Herkunft explizit | ja: `sources`, Fussnoten pro Aussage, Vertrauensstufen |
| keine Embeddings / Vektor-DB | stimmt; Suche ist Sache des Konsumenten |

## ADK

ADK 2.15.0 kennt OKF nicht (kein Treffer im Quellcode). Integration über `FunctionTool`
(`tools/function_tool.py`) bzw. eine Unterklasse von `BaseToolset` (`tools/base_toolset.py`).
`SkillToolset` (`tools/skill_toolset.py`) lädt Agent Skills (Anweisungen und Skripte)
ebenfalls schrittweise, ist aber kein Wissensformat.
