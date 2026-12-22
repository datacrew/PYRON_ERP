---
titel: Ausschussanalyse – Ausschuss und Nacharbeit auswerten und Ursachen klären
bereich: Produktion
modul: ausschuss
seiten: ausschuss:*
stichworte: Ausschuss, Ausschussanalyse, Ausschussquote, Nacharbeit, Nacharbeitsquote, Pareto, Fehlerart, Fehlerkatalog, Ausschussgrund, Grund, Ursache, Maßnahme, Befund, ungeklärt, ohne Befund, 8D, 8D-Report, Reklamation, Lieferantenreklamation, Qualität, Linie, Produktionslinie, Arbeitsplatz, Artikel, Fertigungsauftrag, Zeitraum, Kalenderwoche, CSV, Export
reihenfolge: 44
---
Die **Ausschussanalyse** zeigt, wo Ausschuss und Nacharbeit entstehen, und hilft, die Ursachen strukturiert zu
klären. Die Mengen kommen **immer aus den Rückmeldungen der Fertigung** – hier wird nichts doppelt erfasst.

## Analyse

1. Zeitraum wählen (Standard: die letzten 30 Tage, höchstens 366 Tage) und bei Bedarf nach Linie, Arbeitsplatz,
   Artikel, Auftrag, Ausschussgrund oder Fehlerart filtern.
2. **Gruppierung** nach Artikel, Produktionslinie, Arbeitsplatz, Fertigungsauftrag, Ausschussgrund, Fehlerart oder
   Tag / Kalenderwoche / Monat; **Pareto nach** Ausschuss oder Nacharbeit.
3. Ein Klick auf die Bezeichnung einer Zeile öffnet die zugehörigen **Rückmeldungen**. **CSV-Export** speichert die Tabelle (z. B. für Excel).

| Spalte | Bedeutung |
|---|---|
| Gefertigt | Gut + Ausschuss aller Rückmeldungen der Gruppe |
| Ausschuss / Quote | Ausschussmenge, Quote = Ausschuss ÷ gefertigt (wie Kennzahl „Ausschussquote") |
| Nacharbeit / Quote | Nacharbeitsmenge, Quote = Nacharbeit ÷ gefertigt |
| Rückmeldungen / ohne Befund | Rückmeldungen mit Ausschuss oder Nacharbeit, davon noch nicht geklärt |
| Anteil / kumuliert | Anteil am gesamten Ausschuss (bzw. an der Nacharbeit), aufsummiert – die ersten Zeilen bis ca. 80 % sind die Hauptverursacher |

Bei Gruppierung nach **Grund** oder **Fehlerart** bezieht sich die Quote auf die gesamte gefertigte Menge – die
Zeilen ergeben zusammen die Gesamtquote. Gehört ein Arbeitsplatz zu mehreren **Linien**, erscheint er bei jeder.

## Befund erfassen

1. Über **Ohne Befund** (Kopfleiste) die Rückmeldungen mit Ausschuss oder Nacharbeit ohne Klärung öffnen.
2. **Befund erfassen** (Recht *anlegen*): **Fehlerart** wählen – sie muss zum Ausschussgrund der Rückmeldung passen –
   sowie **Ursache** und **Maßnahme** (Verbleib der Teile, Abstellmaßnahme) eintragen. Optional einen bestehenden
   **8D-Report** oder eine **Lieferantenreklamation** verknüpfen.
3. Offene Befunde können bearbeitet werden (Recht *ändern*); jede Änderung steht im **Protokoll**.
4. **Abschließen** (Recht *freigeben*) – nur mit Ursache und Maßnahme. Danach ist der Befund festgeschrieben;
   **Wiedereröffnen** geht mit Angabe eines Grunds.
5. **8D-Report anlegen** (Recht *freigeben* und *Prüfmittel & QS – anlegen*): erzeugt einen internen 8D-Report mit
   vorbelegter Problembeschreibung und verknüpft ihn. Weitere Befunde mit demselben Problem können diesen 8D-Report
   ebenfalls auswählen.

## Gut zu wissen

- **Mengen oder Grund falsch?** Die Korrektur erfolgt in der Rückmeldung (Produktion), nicht im Befund.
- Je Rückmeldung gibt es **einen** Befund; Befunde werden nie gelöscht.
- **Reine Nacharbeit** hat keinen Grund in der Rückmeldung – sie gilt als „ungeklärt", bis ein Befund mit Fehlerart
  vorliegt.
- Den **Fehlerkatalog** (Kopfleiste) pflegt die Qualitätssicherung. Nicht mehr benötigte Fehlerarten bitte
  **deaktivieren** statt löschen; Code und Grund sind fest, sobald Befunde darauf verweisen.
- Es gibt **keine Auswertungen je Person** – Mitarbeiter der Rückmeldung werden hier nicht angezeigt.
