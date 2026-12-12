---
titel: Prüfmittel, 8D-Reports und Erstmuster
bereich: Produktion
modul: pruefmittel
seiten: pruefmittel:*
stichworte: Prüfmittel, Prüfmittelverwaltung, Messmittel, Lehre, Messschieber, Kalibrierung, Kalibrierintervall, Kalibriernachweis, Kalibrierschein, DAkkS, Fälligkeit, Ampel, gesperrt, ausgemustert, 8D, 8D-Report, D1, D8, Reklamation, Kundenreklamation, Lieferantenreklamation, RMA, Abweichung, Ursachenanalyse, Abstellmaßnahme, Erstmuster, Erstmusterprüfbericht, EMPB, Bemusterung, PPAP, Merkmal, Toleranz, Messwert, Freigabe, bedingt freigegeben, Qualitätssicherung, QS, Qualitätsbeauftragter, GoBD, SHA-256, Protokoll
reihenfolge: 79
---
Unter **Prüfmittel & QS** verwalten Sie Ihre **Prüf- und Messmittel** mit Kalibrierintervall und Fälligkeitsampel, bearbeiten Reklamationen strukturiert als **8D-Report** und dokumentieren **Erstmusterprüfberichte (EMPB)** mit Merkmalen, Toleranzen und Messwerten. Kalibriernachweise, abgeschlossene Berichte und das Protokoll sind **unveränderbar** (SHA-256-Prüfsumme, Schutz in der Datenbank).

## Wer darf was?

| Recht im Modul „Prüfmittel & QS" | Erlaubt | Standardprofile |
|---|---|---|
| Lesen | Übersicht, Prüfmittel, Kalibrierungen, 8D-Reports, Erstmuster, Protokoll und PDF-Berichte ansehen | alle unten genannten, Nur Lesen |
| Anlegen | Kalibrierung erfassen, 8D-Report und Erstmusterprüfbericht anlegen | Qualitätsbeauftragter, Sachbearbeiter Einkauf, Fertigungsleitung, Produktion, Lagerist |
| Ändern | Prüfmittel pflegen, offene 8D-Reports und EMPB bearbeiten (Disziplinen, Merkmale, Messwerte), 8D-Stufe vor/zurück, Fälligkeiten prüfen | Qualitätsbeauftragter, Sachbearbeiter Einkauf, Fertigungsleitung |
| Freigeben | 8D-Report abschließen, EMPB entscheiden, Prüfmittel sperren/entsperren | Qualitätsbeauftragter, Sachbearbeiter Einkauf, Leitung |
| Löschen | Prüfmittel ausmustern, 8D-Report bzw. EMPB stornieren | Qualitätsbeauftragter, Sachbearbeiter Einkauf |

## Prüfmittel und Kalibrierung

Jedes Prüfmittel erhält eine Nummer `PM-nnnnn` (oder eine eigene), ein **Kalibrierintervall in Monaten** und eine **Vorwarnzeit in Tagen**. Die Ampel zeigt den Zustand:

| Ampel | Bedeutung |
|---|---|
| grün – i. O. | gültig kalibriert |
| gelb – bald fällig | Fälligkeit liegt innerhalb der Vorwarnzeit |
| rot – überfällig | Fälligkeit überschritten oder noch nie kalibriert |
| gesperrt | manuell oder wegen Kalibrierung „n. i. O." bzw. Überfälligkeit gesperrt |
| ausgemustert | dauerhaft außer Betrieb |

Mit **Kalibrierung erfassen** legen Sie einen Nachweis `KAL-JJJJ-nnnnn` an (Datum, Ergebnis, Dienstleister, Zertifikat, Normal, Messwerte). Ergebnis **i. O.** oder **i. O. nach Justierung** setzt die nächste Fälligkeit (Datum + Intervall) und hebt eine Sperre auf; **n. i. O.** sperrt das Prüfmittel sofort. Das Kalibrierdatum darf nicht in der Zukunft liegen und nicht vor der letzten Kalibrierung. Den **Kalibriernachweis** erhalten Sie als PDF.

Gesperrte, ausgemusterte oder überfällige Prüfmittel können in Erstmusterprüfberichten **nicht verwendet** werden.

## Fälligkeiten prüfen (automatisch)

Der Zeitplan **„Prüfmittel: Kalibrierfälligkeiten"** läuft täglich über die [Hintergrundaufträge](hilfe:jobs): Überfällige aktive Prüfmittel werden **gesperrt**, bald fällige gemeldet (Ergebnis im Protokoll und im Hintergrundauftrag). In der Übersicht starten Sie die Prüfung mit **Fälligkeiten jetzt prüfen** auch sofort.

## 8D-Report

Ein 8D-Report (`8D-JJJJ-nnnn`) wird frei, aus einer **Lieferantenreklamation** ([Abweichung](hilfe:lieferantenqualitaet)) oder aus einer **Kundenreklamation** ([RMA](hilfe:rma)) angelegt – dort über die Schaltfläche **8D-Report anlegen**. Kopf, Problembeschreibung (D2) und Sofortmaßnahmen (D3) werden aus der Reklamation vorbelegt; verknüpfte Reports erscheinen in der Reklamation.

| Stufe | Pflichtfelder vor dem Weiterschalten |
|---|---|
| D1/D2 Team & Problembeschreibung | D1 Team, D2 Problembeschreibung |
| D3 Sofortmaßnahmen | D3 |
| D4 Ursachenanalyse | D4 |
| D5/D6 Abstellmaßnahmen & Umsetzung | D5, D6 |
| D7 Vorbeugung | D7 |
| D8 Abschluss | D8 – danach **Abschließen** |

**Zurück** schaltet eine Stufe zurück. Der Abschluss ist nur auf D8 möglich und schreibt den Report mit SHA-256-Prüfsumme fest; offene Reports können storniert werden (mit Grund). Der **8D-Report** steht als PDF bereit.

## Erstmusterprüfbericht (EMPB)

Ein EMPB (`EMPB-JJJJ-nnnn`) gilt für einen Artikel – als Erstmuster des Lieferanten (Wareneingang) oder als Bemusterung an den Kunden – mit Anlass, Zeichnung/Index, Mustermenge und Los.

* **Messende Merkmale:** Sollwert mit unterer/oberer Toleranz; der Istwert wird automatisch **i. O.** oder **n. i. O.** bewertet.
* **Attributive Merkmale:** Vorgabe (z. B. „gratfrei"), Befund und Ergebnis von Hand.
* Messwerte erfassen Sie in der Merkmaltabelle für alle Zeilen auf einmal.

**Entscheiden:** *Freigegeben* nur, wenn alle Merkmale i. O. sind; *bedingt freigegeben* oder *abgelehnt – Nachbemusterung* verlangen eine Begründung bzw. Auflagen. Merkmale ohne Ergebnis verhindern den Abschluss. Danach sind Bericht und Merkmale unveränderbar; der **Erstmusterprüfbericht** steht als PDF bereit.

## GoBD und Protokoll

Kalibriernachweise sind ab dem Anlegen unveränderbar und nicht löschbar, 8D-Reports und EMPB ab dem Abschluss bzw. Storno; Berichte werden nie gelöscht, sondern storniert. Jede Aktion steht im [Protokoll](url:pruefmittel:protokoll). „Prüfsumme gültig" zeigt in den Ansichten, dass der festgeschriebene Text unverändert ist. Der Befehl `erp_pruefen` kontrolliert die Schutz-Trigger.

## REST-API

Unter `/api/v1/pruefmittel/` stehen Prüfmittel (Aktionen `kalibrieren`, `kalibrierungen`, `sperren`, `entsperren`, `ausmustern`, `faelligkeit`), Kalibrierungen (`pdf`), 8D-Reports (`weiter`, `zurueck`, `abschliessen`, `stornieren`, `pdf`), Erstmuster (`merkmal`, `abschliessen`, `stornieren`, `pdf`), Merkmale, das Protokoll und `kennzahlen/` bereit – mit denselben Rechten wie in der Oberfläche. Fachliche Fehler liefern **409** mit `{"fehler": …}`.
