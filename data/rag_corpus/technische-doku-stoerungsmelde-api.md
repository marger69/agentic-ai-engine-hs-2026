# Technische Dokumentation: Störungsmelde-API v2

**Fiktives Beispieldokument** für den RAG-Beispielkorpus. Firmen, Produkte und Werte sind erfunden.

Version 2.0, Oktober 2026 — Talwerk Energie AG, Abteilung IT

## 1. Überblick

Die Störungsmelde-API nimmt Meldungen zu Stromausfällen entgegen und liefert den aktuellen
Störungsstatus pro Gebiet. Sie wird von der Talwerk-App, vom Kundenportal und von der
Netzleitstelle genutzt. Seit Version 2 werden Meldungen automatisch mit den Ausfallereignissen der
Smart-Meter-Gateways (Projekt NOVA) abgeglichen: Fällt bei mehreren Gateways in einem Strassenzug
die Spannung weg, eröffnet die API selbst eine Störung, auch wenn noch niemand angerufen hat.

Basis-URL (Testumgebung): `https://api.test.talwerk.example/stoerungen/v2`

## 2. Authentifizierung

- Clients authentifizieren sich mit OAuth 2.0 (Client Credentials).
- Das Access Token ist 15 Minuten gültig und wird im Header `Authorization: Bearer <token>`
  mitgeschickt.
- Scopes: `stoerung:melden` (App, Portal), `stoerung:lesen` (alle), `stoerung:verwalten`
  (nur Netzleitstelle).

## 3. Endpunkte

### 3.1 Störung melden

`POST /meldungen`

```json
{
  "adresse": "Hangstrasse 14, 8899 Seewil",
  "art": "STROMAUSFALL",
  "beschreibung": "Seit 21:30 kein Strom im ganzen Haus",
  "kontakt": { "telefon": "+41 00 000 00 00" },
  "zeitpunkt": "2026-10-29T21:30:00+01:00"
}
```

Zulässige Werte für `art`: `STROMAUSFALL`, `SPANNUNGSSCHWANKUNG`, `LEITUNG_BESCHAEDIGT`,
`STRASSENBELEUCHTUNG`.

Antwort `201 Created`:

```json
{
  "meldung_id": "M-2026-104233",
  "stoerung_id": "S-2026-0871",
  "status": "ZUGEORDNET",
  "hinweis": "Die Störung ist bekannt. Ein Team ist unterwegs."
}
```

Ist die Adresse einer bekannten Störung zugeordnet, verweist `stoerung_id` auf diese. Sonst
eröffnet die API eine neue Störung mit Status `NEU`.

**Sicherheitsregel:** Meldungen der Art `LEITUNG_BESCHAEDIGT` lösen immer einen Alarm in der
Netzleitstelle aus. Die App zeigt zusätzlich den Hinweis: «Halten Sie mindestens 10 Meter Abstand
zu beschädigten Leitungen.»

### 3.2 Störungsstatus abfragen

`GET /stoerungen?gebiet=seewil&status=aktiv`

Antwort `200 OK` (gekürzt):

```json
[
  {
    "stoerung_id": "S-2026-0871",
    "gebiet": "Seewil",
    "strassen": ["Hangstrasse", "Bergweg"],
    "betroffene_haushalte": 3400,
    "ursache": "Sturmschaden Freileitung",
    "status": "IN_BEARBEITUNG",
    "erwartete_behebung": "2026-10-30T03:30:00+01:00"
  }
]
```

### 3.3 Status ändern (nur Netzleitstelle)

`PATCH /stoerungen/{stoerung_id}` mit `{"status": "BEHOBEN"}`. Alle zugeordneten Meldenden
erhalten eine Push-Nachricht oder SMS.

## 4. Statusmodell

`NEU` → `ZUGEORDNET` → `IN_BEARBEITUNG` → `BEHOBEN` → `ABGESCHLOSSEN`

Eine Störung wird nach 24 Stunden im Status `BEHOBEN` automatisch abgeschlossen.

## 5. Fehler

| HTTP | Code | Bedeutung |
|---|---|---|
| 400 | `ADRESSE_UNBEKANNT` | Adresse liegt nicht im Versorgungsgebiet |
| 401 | `TOKEN_UNGUELTIG` | Token fehlt oder ist abgelaufen |
| 403 | `SCOPE_FEHLT` | Client hat nicht den nötigen Scope |
| 429 | `ZU_VIELE_ANFRAGEN` | Mehr als 60 Anfragen pro Minute und Client |
| 503 | `WARTUNG` | Wartungsfenster (Sonntag 02:00–03:00) |

## 6. Lastverhalten

Bei Sturmereignissen steigt die Zahl der Meldungen stark an. Beim Föhnsturm vom 29. Oktober 2026
gingen innert einer Stunde rund 1'900 Meldungen ein. Die API skaliert automatisch auf bis zu
8 Instanzen. Die Rate-Limits pro Client bleiben bestehen; die Talwerk-App fasst Meldungen
derselben Adresse innerhalb von 10 Minuten zusammen.

## 7. Änderungen gegenüber Version 1

- Automatischer Abgleich mit Ausfallereignissen der Smart-Meter-Gateways
- Neues Feld `betroffene_haushalte`
- Push-Benachrichtigung bei Statusänderung
- Version 1 wird am 31. März 2027 abgeschaltet
