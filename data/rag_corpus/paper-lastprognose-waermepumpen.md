# Kurzprognose der Last von Wärmepumpen in einem ländlichen Verteilnetz: Ein Vergleich einfacher Modelle

**Fiktives Beispieldokument** für den RAG-Beispielkorpus. Autorinnen, Daten und Ergebnisse sind erfunden.

*N. Graf¹, T. Roth¹, M. Steiner²*
¹ Talwerk Energie AG, Seewil · ² Institut für Energiesysteme (fiktiv)

Arbeitspapier, November 2026

## Abstract

Wärmepumpen verschieben die Last in ländlichen Verteilnetzen: An kalten Morgen steigt die Spitze,
die Netzbetreiber planen müssen. Wir vergleichen drei einfache Verfahren für die Prognose der
Last am nächsten Tag in 15-Minuten-Auflösung: ein Vortagesmodell, eine lineare Regression mit
Aussentemperatur und ein Gradient-Boosting-Modell. Datengrundlage sind 15-Minuten-Werte von
214 Haushalten mit Wärmepumpe aus einem Pilotgebiet mit intelligenten Messsystemen, deren
Bewohnerinnen und Bewohner der Datennutzung zugestimmt haben. Über acht Winterwochen erreicht das
Gradient-Boosting-Modell den kleinsten mittleren absoluten prozentualen Fehler (MAPE 9,8 %),
gefolgt von der Regression (12,1 %) und dem Vortagesmodell (17,4 %). Bei der Tagesspitze ist der
Vorsprung des komplexeren Modells kleiner (Spitzenfehler 6,9 % gegenüber 8,2 %). Für die
Netzplanung genügt daher oft ein temperaturabhängiges lineares Modell.

## 1. Einleitung

Bis 2030 soll sich die Zahl der Wärmepumpen in der Schweiz deutlich erhöhen. In ländlichen Netzen
mit langen Leitungen kann das die Spannungshaltung gefährden, besonders an kalten, windstillen
Morgen. Netzbetreiber brauchen deshalb Prognosen für den nächsten Tag. Grosse Modelle mit vielen
Eingangsgrössen sind für kleine Betreiber oft zu aufwendig. Unsere Frage lautet: **Wie viel
Genauigkeit gewinnt ein maschinelles Lernmodell gegenüber einfachen Verfahren, und lohnt sich das
für die Planung?**

## 2. Daten

- **Messdaten:** 15-Minuten-Werte der Wirkleistung von 214 Haushalten mit Wärmepumpe im Gebiet
  Oberdorf, 1. Dezember 2025 bis 28. Februar 2026. Nur Haushalte mit Einwilligung zur Übermittlung
  von 15-Minuten-Werten wurden einbezogen.
- **Wetterdaten:** stündliche Aussentemperatur und Globalstrahlung einer Messstation in 4 km
  Entfernung, auf 15 Minuten interpoliert.
- **Kalender:** Wochentag, Feiertage, Schulferien.

Ausgeschlossen wurden 11 Tage mit Datenlücken über 5 Prozent. Für das Training dienten die ersten
fünf Wochen, für den Test die letzten acht Wochen (rollierend, Neuanpassung wöchentlich).

## 3. Methoden

1. **Vortagesmodell:** Die Last eines Viertelstundenintervalls entspricht der Last im gleichen
   Intervall am Vortag (am Montag: Freitag der Vorwoche).
2. **Lineare Regression:** Last je Intervall als Funktion von prognostizierter Aussentemperatur,
   Heizgradstunden, Wochentag und Tagesstunde.
3. **Gradient Boosting:** gleiche Eingangsgrössen plus Strahlung und verzögerte Lastwerte;
   300 Bäume, Tiefe 4, Hyperparameter mit Zeitreihen-Kreuzvalidierung gewählt.

Als Wetterprognose verwenden wir in allen Modellen die tatsächlich gemessene Temperatur. Die
Ergebnisse sind daher eine **obere Schranke** der erreichbaren Genauigkeit.

## 4. Ergebnisse

| Modell | MAPE gesamt | Fehler Tagesspitze | Rechenzeit Training |
|---|---|---|---|
| Vortagesmodell | 17,4 % | 14,6 % | – |
| Lineare Regression | 12,1 % | 8,2 % | < 1 s |
| Gradient Boosting | 9,8 % | 6,9 % | 41 s |

Die grössten Fehler aller Modelle treten bei raschen Temperaturwechseln auf, etwa beim Föhn.
An Tagen mit Föhneinfluss stieg der MAPE des Gradient-Boosting-Modells auf 15,3 %.

## 5. Diskussion

Das Gradient-Boosting-Modell ist im Mittel am genauesten. Für die Netzplanung zählt aber vor allem
die Tagesspitze. Dort liegt es nur 1,3 Prozentpunkte vor der Regression. Die Regression ist
einfacher zu erklären und zu betreiben. Die wichtigste Einschränkung ist die Verwendung gemessener
statt prognostizierter Temperaturen. Zudem stammt die Stichprobe aus einem einzigen Gebiet und
umfasst nur Haushalte, die der Datennutzung zugestimmt haben; sie ist daher nicht repräsentativ.

## 6. Fazit

Für kleine Netzbetreiber empfiehlt sich als Einstieg eine temperaturabhängige lineare Regression.
Ein komplexeres Modell lohnt sich, wenn auch der Tagesverlauf (etwa für Flexibilitätsmärkte)
wichtig ist. Nächster Schritt ist ein Test mit echten Wetterprognosen über den ganzen Winter 2026/27.
