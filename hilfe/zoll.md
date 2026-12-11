---
titel: Zoll – Zollsätze und Einfuhrkalkulation
bereich: Einkauf
modul: stammdaten, einkauf
seiten: zoll:*
stichworte: Zoll, Zolltarifnummer, Warennummer, KN, TARIC, Ursprungsland, Präferenz, Ursprungsnachweis, Zollsatz, Drittlandszollsatz, erga omnes, EUSt, Einfuhrumsatzsteuer, Zollwert, CIF, Einfuhr, Import, Einstandspreis, Fracht, Versicherung, Nettogewicht, Bruttogewicht, CSV-Import
reihenfolge: 63
---
Mit dem Bereich **Zoll** pflegen Sie Zollsätze je Warennummer und Ursprungsland und rechnen für Einfuhren aus Drittländern einen **Referenz-Einstandspreis** aus: Warenwert, Fracht und Versicherung ergeben den Zollwert, daraus folgen Zoll, Einfuhrumsatzsteuer (EUSt) und mit den Nebenkosten der Einstandspreis je Einheit.

> **Wichtig:** Alle Ergebnisse sind **Referenzwerte** – eine unverbindliche Schätzung auf Basis der von Ihnen gepflegten Sätze. Sie ersetzen weder den Zollbescheid noch die Zollanmeldung (ATLAS). Die Sätze werden nicht automatisch aus dem EZT-Online abgerufen.

## Zollangaben am Artikel

Im Artikel (**Stammdaten → Artikel**) gibt es dafür diese Felder:

- **Zolltarifnummer:** 8-stellig (KN, z. B. für Intrastat) oder 10-stellig (TARIC, für die Einfuhr). Leerzeichen, Punkte und Bindestriche dürfen Sie mit eingeben („8481 80 81“), sie werden beim Speichern entfernt.
- **Ursprungsland:** ISO-Code mit zwei Buchstaben, z. B. `CN`, `US`, `KR`.
- **Bruttogewicht** und **Nettogewicht** je Einheit in kg. Das Nettogewicht darf nicht größer als das Bruttogewicht sein.
- **Präferenzberechtigt:** Setzen Sie den Haken, wenn für den Artikel ein gültiger Ursprungsnachweis vorliegt (z. B. Lieferantenerklärung, REX). Dann wird der Präferenzzollsatz verwendet, wenn einer gepflegt ist.

## Zollsätze pflegen

Unter **Stammdaten → Zollsätze** (oder **Zoll → Zollsätze**) sehen Sie alle Sätze mit ihrem Status *gültig*, *geplant* oder *abgelaufen*.

- **Warennummer:** 2 bis 10 Ziffern. Ein Satz gilt für alle Zolltarifnummern, die mit diesen Ziffern beginnen. Gibt es mehrere passende Sätze, gewinnt die längste Warennummer.
- **Ursprungsland:** leer lassen, wenn der Satz für alle Drittländer gilt (*erga omnes*). Ein landesspezifischer Satz hat Vorrang.
- **Drittlandszollsatz**, **Präferenzzollsatz** (leer = keine Präferenz) und **EUSt-Satz** (Standard 19 %, ermäßigt 7 %).
- **Gültig ab / bis** und **Quelle** (z. B. „EZT-Online, Abruf 01.12.2026“).

Mit **Satz prüfen** oben in der Liste sehen Sie, welcher Satz für eine Zolltarifnummer und ein Land an einem Stichtag gilt.

### Keine Rückwirkung

Sätze werden nie rückwirkend geändert, damit ältere Kalkulationen nachvollziehbar bleiben:

- Ein **neuer Satz** für eine Warennummer/Land-Kombination, die es schon gibt, beginnt frühestens **heute**. Der bisher laufende Satz endet automatisch am Vortag.
- Nur die **Ersterfassung** darf in der Vergangenheit beginnen.
- Einen laufenden Satz können Sie **beenden** – frühestens zum gestrigen Tag.
- Ein noch **nicht wirksamer** Satz (Beginn in der Zukunft) lässt sich korrigieren oder löschen. Wirksame und abgelaufene Sätze sind gesperrt; die Datenbank verhindert jede Änderung.

### CSV-Import

Unter **Zollsätze → CSV-Import** laden Sie viele Sätze auf einmal. Laden Sie zuerst die **Vorlage** herunter. Spalten: `warennummer;ursprungsland;drittlandszollsatz;praeferenzzollsatz;eust_satz;gueltig_ab;gueltig_bis;quelle;bemerkung`. Pflicht sind Warennummer, Drittlandszollsatz und Gültig ab. Trennzeichen Semikolon oder Komma, Dezimalkomma oder -punkt, Datum als TT.MM.JJJJ oder JJJJ-MM-TT, Zeichensatz UTF-8 oder Windows-1252 (Excel).

Jede Zeile wird wie eine Einzelerfassung geprüft. Fehlerhafte Zeilen werden mit Zeilennummer und Grund angezeigt und übersprungen, die übrigen werden importiert. Mit **Nur prüfen** sehen Sie das Ergebnis, ohne etwas zu speichern.

## Einfuhrkalkulation

Eine Kalkulation starten Sie

- aus einer **Bestellung** mit dem Button **Einfuhrkalkulation** – alle Positionen werden mit Nettobetrag, Zollangaben und Gewicht übernommen,
- aus einem **Artikel** mit dem Button **Einfuhrkalkulation**,
- oder frei unter **Einkauf → Einfuhrkalkulation → Neue Kalkulation**.

Geben Sie im Kopf an: **Stichtag** der Zollsätze, **Währung** und **Kurs** (Fremdwährung je 1 EUR), **Fracht bis EU-Grenze**, **Versicherung**, **Fracht ab EU-Grenze** bis zum Bestimmungsort und **sonstige Nebenkosten** (z. B. Abfertigungsgebühr). Die Kopfkosten werden nach **Warenwert** oder **Bruttogewicht** auf die Positionen verteilt; ein Rundungscent geht an die größte Position. Je Position können Sie Warennummer, Ursprung und Präferenz anpassen oder einen **Zollsatz manuell** vorgeben (z. B. aus einer verbindlichen Zolltarifauskunft).

**Berechnen** zeigt das Ergebnis, **Speichern** legt die Kalkulation unveränderbar ab (Nummer EK-00001 …).

### Rechenweg

| Größe | Berechnung |
|---|---|
| Warenwert EUR | Warenwert ÷ Kurs |
| Zollwert | Warenwert EUR + Fracht bis Grenze + Versicherung |
| Zoll | Zollwert × Zollsatz |
| EUSt-Bemessung | Zollwert + Zoll + Fracht ab Grenze |
| EUSt | EUSt-Bemessung × EUSt-Satz (als Vorsteuer abziehbar, daher nicht im Einstandspreis) |
| Einstandswert | Zollwert + Fracht ab Grenze + Nebenkosten + Zoll |
| Einstandspreis | Einstandswert ÷ Menge |

**Beispiel:** Warenwert 10.000 €, Fracht bis Grenze 800 €, Versicherung 200 € → Zollwert 11.000 €. Bei 2,2 % Zoll sind das 242,00 €. Mit 300 € Fracht ab Grenze ergibt sich eine EUSt-Bemessung von 11.542 € und bei 19 % eine EUSt von 2.192,98 €. Mit 100 € Nebenkosten beträgt der Einstandswert 11.642,00 €, bei 100 Stück also 116,42 € je Stück.

Vereinfachung: Sonstige Nebenkosten fließen nicht in die EUSt-Bemessung ein.

## Referenz-Einstandspreis in der Artikelbewertung

- Im **Artikel** sehen Sie den Referenz-Einstandspreis aus der jüngsten gespeicherten Kalkulation.
- Der Bericht **Artikelbewertung: Referenz-Einstandspreise (Einfuhr)** unter **Berichte** stellt je Artikel Stamm-Einkaufspreis, gleitenden Durchschnittspreis und Referenz-Einstandspreis mit dem Aufschlag gegenüber.

Der Referenz-Einstandspreis ändert **keine** Lagerbewertung und keine Buchung.

## Rechte

- **Zollsätze ansehen:** Modul *Stammdaten*, Recht *lesen*.
- **Zollsätze anlegen, beenden, korrigieren, importieren:** Modul *Stammdaten*, Recht *ändern*. Löschen eines noch nicht wirksamen Satzes: zusätzlich *löschen*.
- **Kalkulationen ansehen:** Modul *Einkauf*, Recht *lesen*. **Berechnen und speichern:** Modul *Einkauf*, Recht *anlegen*.

## Hinweise

- Sitzt der Lieferant in der EU, weist die Kalkulation darauf hin: Das ist ein innergemeinschaftlicher Erwerb, keine Einfuhr.
- Für die REST-API gibt es `/api/v1/zoll/saetze/` (mit `finden` und `beenden`) und `/api/v1/zoll/kalkulationen/` (mit `berechnen`).
