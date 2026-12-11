---
titel: Intrastat – Monatsmeldungen Eingang und Versendung
bereich: Finanzen
modul: intrastat
seiten: intrastat:*
stichworte: Intrastat, Meldung, Statistik, Destatis, IDEV, INSTAT, XML, CSV, Eingang, Versendung, innergemeinschaftlich, EU, Warennummer, KN, Ursprungsland, Partnerland, Eigenmasse, Rechnungsbetrag, Art des Geschäfts, Verkehrszweig, Bundesland, Meldeschwelle, Schwellenwert, Melder-ID, Berichtigung, USt-IdNr.
reihenfolge: 76
---
Unter **Intrastat** erstellen Sie die monatliche Meldung über den innergemeinschaftlichen Warenverkehr an das Statistische Bundesamt (Destatis). Das ERP sammelt die Daten aus den Wareneingängen (**Eingang**) und Lieferscheinen (**Versendung**), fasst sie zusammen, prüft sie und erzeugt eine Datei für den Upload in **IDEV**.

> **Wichtig:** Die Meldung wird **nicht automatisch übermittelt**. Sie laden die XML- oder CSV-Datei selbst in IDEV hoch. Formate, Schwellenwerte und Ihre Melder-ID sollten Sie vor dem ersten echten Upload mit Ihrem Steuerberater bzw. Destatis abstimmen. Bis dahin bleibt das **Testkennzeichen** eingeschaltet.

## Einrichtung

Unter **Intrastat → Einstellungen** pflegen Sie einmalig:

- **Melder-ID** (16 Stellen): Bundesland-Schlüssel des Finanzamts (2 Stellen), Steuernummer ohne Trennzeichen (11 Stellen; eine 10-stellige Nummer wird mit „0“ ergänzt) und Unterscheidungsnummer (meist `000`).
- **Bundesland** Ihres Betriebs sowie Standardwerte für **Art des Geschäfts** (meist 11 = Kauf/Verkauf) und **Verkehrszweig** (meist 3 = Straße).
- **Ansprechpartner**, Telefon und E-Mail (leer = Angaben aus dem Mandanten).
- **Meldeschwellen** für Eingang und Versendung (Vorbelegung 3 Mio. € bzw. 1 Mio. € – bitte jährlich prüfen) und bei Bedarf **immer meldepflichtig**, wenn Destatis Sie unabhängig von der Schwelle angeschrieben hat.

Am **Artikel** brauchen Sie **Zolltarifnummer** (mindestens 8 Stellen), **Ursprungsland** und das **Nettogewicht**. Fehlt das Nettogewicht, wird das Bruttogewicht verwendet und ein Hinweis angezeigt. Beim **Geschäftspartner** muss die Anschrift das richtige Land haben; für die Versendung brauchen Sie die **USt-IdNr.** des Kunden.

## Woher die Daten kommen

| Richtung | Quelle | Wert | Partnerland |
|---|---|---|---|
| Eingang | Wareneingangspositionen mit Eingangsdatum im Monat (ohne an den Lieferanten zurückgesandte Ware) | Menge × Bestellpreis netto | Land der Hauptadresse des Lieferanten |
| Versendung | Lieferscheine mit gebuchtem Warenausgang und Lieferdatum im Monat | Anteiliger Nettobetrag der Auftragsposition nach Rabatt | Lieferland des Lieferscheins |

Gemeldet werden nur Partner in einem **anderen EU-Mitgliedstaat** (und Nordirland, `XI`). Bei der Versendung von Waren mit ausländischem Ursprung wird als Bundesland automatisch **99** gesetzt.

Vorgänge mit gleicher Warennummer, gleichem Partner- und Ursprungsland, gleicher Art des Geschäfts, gleichem Verkehrszweig, Bundesland und USt-IdNr. werden zu **einer Position** zusammengefasst. Eigenmasse und Beträge werden in der Datei auf volle kg bzw. € gerundet (Werte unter 1 werden zu 1).

Rücksendungen, Gutschriften und Lohnveredelung erfasst das ERP **nicht automatisch** – korrigieren Sie solche Fälle in der Meldung von Hand.

## Übersicht und Schwellenprüfung

Die **Übersicht** zeigt je Richtung die Vorjahressumme, die laufende Summe des Jahres und ab welchem Monat Meldepflicht besteht:

- Wurde die Schwelle im **Vorjahr** überschritten, sind Sie das ganze Jahr meldepflichtig.
- Sonst beginnt die Meldepflicht mit dem Monat, in dem die **kumulierte Summe** des laufenden Jahres die Schwelle überschreitet.

Darunter sehen Sie für die letzten 12 Monate, ob eine Meldung nötig ist, ob sie schon vorliegt und bis wann sie abzugeben ist (10. Arbeitstag nach Monatsende; Feiertage sind nicht berücksichtigt).

## Meldung erstellen und abschließen

1. **Neue Meldung:** Richtung und Monat wählen. Das ERP erfasst die Vorgänge und legt einen **Entwurf** an (Nummer INTRA-JJJJ-nnnn). Gibt es schon einen Entwurf für den Monat, wird er neu erfasst.
2. **Prüfen:** Die Plausibilitätsprüfung zeigt **Fehler** (z. B. Warennummer nicht 8-stellig, Ursprungsland fehlt, USt-IdNr. des Empfängers fehlt, Melder-ID unvollständig) und **Warnungen** (z. B. ungewöhnlicher Wert je kg, Bruttogewicht statt Nettogewicht, keine Meldepflicht).
3. **Korrigieren:** Fehler beheben Sie am besten im Artikel bzw. Partner und klicken dann **Neu erfassen**. Einzelne Positionen können Sie auch direkt korrigieren oder entfernen – diese Änderungen gehen beim Neu-Erfassen verloren.
4. **Vorschau:** XML und CSV lassen sich schon im Entwurf herunterladen (Dateiname beginnt mit `ENTWURF-`).
5. **Abschließen:** Erst nach Ablauf des Monats und ohne Fehler. Dabei werden die XML- und die CSV-Datei erzeugt und mit **SHA-256-Prüfsumme** archiviert. Die Meldung ist danach unveränderbar.
6. **Upload:** Laden Sie die archivierte Datei in IDEV hoch.

### Dateiformate

- **INSTAT/XML** (Destatis-Format, Version 6.2): ein Umschlag mit genau einer Meldung. Dateiname `INTRA-JJJJMM-JJJJMMTT-HHMM.xml`.
- **CSV**: Semikolon als Trenner, Kopfzeile, UTF-8. Spalten: Verkehrsrichtung (A = Eingang, D = Versendung), Bezugsmonat, Warennummer, Warenbezeichnung, Partnerland, Ursprungsland, Art des Geschäfts, Verkehrszweig, Bundesland, Eigenmasse kg, Besondere Maßeinheit, Menge besondere Maßeinheit, Rechnungsbetrag EUR, Statistischer Wert EUR, USt-IdNr. Partner. Für die CSV legen Sie in IDEV einmalig eine passende Importdefinition an.

Beispieldateien liegen im Projekt unter `docs/beispiele/intrastat_*`.

## Berichtigung

Eine abgeschlossene Meldung lässt sich nicht ändern oder löschen – das verhindert die Datenbank (GoBD). Für Korrekturen legen Sie in der Meldung eine **Berichtigungsmeldung** mit Grund an. Sie enthält die aktuellen Daten des Monats und verweist auf die ursprüngliche Meldung, die unverändert archiviert bleibt. Die Berichtigung prüfen und schließen Sie ab wie eine normale Meldung und übermitteln sie in IDEV als Korrektur.

## Rechte

- **Ansehen und Dateien herunterladen:** Modul *Intrastat*, Recht *lesen*.
- **Meldung erstellen, neu erfassen, Berichtigung anlegen:** Recht *anlegen*. **Positionen korrigieren und Einstellungen ändern:** Recht *ändern*.
- **Abschließen:** Recht *freigeben*. **Entwurf verwerfen:** Recht *löschen*.

Im Profil **Buchhaltung** sind alle Rechte enthalten, **Leitung** darf lesen und freigeben, Einkauf und Vertrieb nur lesen.

## REST-API

`/api/v1/intrastat/meldungen/` (Anlegen mit Richtung, Jahr, Monat; Aktionen `aktualisieren`, `pruefung`, `abschliessen`, `berichtigen`, `xml`, `csv`; dazu `schwellen/?jahr=`) und `/api/v1/intrastat/positionen/` (Lesen, Korrektur per PATCH im Entwurf). Fachliche Fehler liefern HTTP 409.
