# Technische Dokumentation: Kommunikations-Gateway SMG-400

**Fiktives Beispieldokument** für den RAG-Beispielkorpus. Firmen, Produkte und Werte sind erfunden.

Version 1.4, Oktober 2026 — interne Betriebsdokumentation Talwerk Energie AG, Abteilung Netze

## 1. Zweck

Das Gateway SMG-400 verbindet bis zu vier Zähler vom Typ MZ-3 in einem Gebäude mit dem
Netzleitsystem von Talwerk. Es liest die Zähler über die lokale Schnittstelle aus, speichert die
Messwerte zwischen und überträgt sie verschlüsselt an das Head-End-System.

## 2. Architektur

```
Zähler MZ-3 ──(M-Bus, lokal)──> Gateway SMG-400 ──(LTE-M / PLC, TLS 1.3)──> Head-End ──> Netzleitsystem
```

- **Lokale Schnittstelle:** M-Bus zu den Zählern, Abfrage alle 60 Sekunden.
- **Weitverkehr:** LTE-M als Standard; Powerline (PLC) als Rückfallebene, wenn das Mobilfunksignal
  schwächer als −110 dBm ist.
- **Speicher:** Ringpuffer für 60 Tage 15-Minuten-Werte. Bei einem Verbindungsunterbruch
  überträgt das Gateway die gepufferten Werte nach, sobald die Verbindung wieder steht.

## 3. Messwerte und Übertragung

| Wert | Erfassung | Übertragung ohne Einwilligung | Übertragung mit Einwilligung |
|---|---|---|---|
| Wirkenergie Bezug/Einspeisung | 15 min | Tageswert, 1× täglich 02:00 | 15-min-Werte, stündlich |
| Momentanleistung | 60 s | nein | nein (nur lokal, Kundenschnittstelle) |
| Spannungsqualität | 10 min | Ereignisse bei Grenzwertverletzung | gleich |

Die Einwilligung wird im Kundenportal erfasst und über das Head-End als Konfiguration an das
Gateway gesendet. Die Umstellung wirkt ab dem nächsten vollen Tag (vgl. AGB Ziffer 5).

## 4. Sicherheit

- Jede Verbindung zum Head-End nutzt **TLS 1.3** mit gegenseitiger Authentifizierung über
  Gerätezertifikate.
- Firmware-Updates werden nur installiert, wenn ihre Signatur gültig ist. Ein fehlgeschlagenes
  Update führt automatisch zur vorherigen Firmware zurück (A/B-Partition).
- Das Gateway hat keine offenen Ports Richtung Internet. Die Fernwartung des Herstellers sieht nur
  Betriebsdaten (Firmware-Stand, Fehlercodes, Signalstärke), keine Messwerte.

## 5. Inbetriebnahme

1. Gateway im Zählerkasten montieren und mit dem M-Bus der Zähler verbinden.
2. Stromversorgung herstellen; die LED «PWR» leuchtet grün.
3. Mit der Montage-App den QR-Code auf dem Gateway scannen. Die App ordnet das Gateway dem
   Messpunkt zu.
4. Warten, bis die LED «NET» grün leuchtet (Verbindung zum Head-End, normalerweise unter 3 Minuten).
5. In der Montage-App «Zähler suchen» wählen. Alle angeschlossenen Zähler müssen erscheinen.
6. Testübertragung auslösen und im Netzleitsystem prüfen, ob der Messpunkt «aktiv» ist.

## 6. Fehlercodes

| Code | Bedeutung | Massnahme |
|---|---|---|
| E101 | Kein Zähler am M-Bus gefunden | Verkabelung prüfen, Zähler neu starten |
| E102 | Zähler antwortet unvollständig | Zähler-Firmware prüfen, ggf. Zähler tauschen |
| E201 | Keine Mobilfunkverbindung | Antennenposition prüfen; PLC-Rückfall aktiv? |
| E202 | TLS-Handshake fehlgeschlagen | Gerätezertifikat abgelaufen oder widerrufen; Netzleitstelle informieren |
| E204 | Zeitsynchronisation fehlgeschlagen | Gateway über Montage-App neu synchronisieren («Zeit setzen»); ab Firmware 2.3.1 behoben |
| E301 | Speicher fast voll (> 90 %) | Verbindungsproblem beheben, damit Werte nachübertragen werden |
| E305 | Firmware-Signatur ungültig | Update abgelehnt; Hersteller und IT-Sicherheit informieren |

**Hinweis zu E204:** Bei Firmware 2.3 verliert das Gateway nach einem Neustart in seltenen Fällen
die Verbindung zum Zeitserver. Die Messwerte erhalten dann falsche Zeitstempel. Das Netzleitsystem
markiert solche Werte als «unplausibel». Bis zum Update auf 2.3.1 müssen betroffene Geräte
manuell synchronisiert werden.

## 7. Firmware-Stände

| Version | Datum | Änderungen |
|---|---|---|
| 2.2 | 06.2026 | Erste Serienversion |
| 2.3 | 09.2026 | PLC-Rückfall, verbesserte Ereignismeldungen |
| 2.3.1 | 11.2026 | Korrektur Zeitsynchronisation (E204) |

## 8. Kontakt

Netzleitstelle Talwerk (24 h), Fachgruppe Messtechnik; Herstellersupport über die Netzleitstelle.
