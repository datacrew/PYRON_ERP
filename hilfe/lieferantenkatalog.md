---
titel: Lieferantenkatalog und Preislisten
bereich: Einkauf & Logistik
modul: einkauf
seiten: einkauf:katalog*
stichworte: Lieferantenartikel, Lieferanten-Artikelnummer, Preisliste, Staffelpreis, Preisstaffel, Mindestmenge, Verpackungseinheit, Lieferzeit, Hauptlieferant, CSV-Import
reihenfolge: 21
---
Der Lieferantenkatalog speichert je Lieferant und Artikel die Konditionen des Lieferanten. Die Bestellmaske übernimmt sie automatisch.

## Was ein Katalogeintrag enthält
- **Lieferanten-Artikelnummer und -Bezeichnung**: erscheinen auf der Bestellung.
- **Einkaufspreis** je Preiseinheit, z. B. 12,50 € je 100 Stück, und **Preisstaffeln** nach Menge („ab 1.000 Stück 11,90 €“).
- **Bestelleinheit und Umrechnungsfaktor**, z. B. 1 Karton = 50 Stk. Bestellungen bleiben in der Lagereinheit, der Preis wird umgerechnet.
- **Mindestmenge**, **Verpackungseinheit** und **Lieferzeit** in Kalendertagen.
- **Gültig ab/bis**: Leere Felder bedeuten unbegrenzt. Zeiträume eines Lieferanten für denselben Artikel dürfen sich nicht überschneiden.
- **Hauptlieferant**: höchstens einer je Artikel. Er wird im Bestellvorschlag verwendet, wenn in den Lagerdaten kein bevorzugter Lieferant gepflegt ist.

## Katalog pflegen
1. Die [Katalogliste](url:einkauf:katalog_liste) öffnen. Sie lässt sich nach Lieferant, Artikel, Gültigkeit und Hauptlieferant filtern.
2. Über [Neuer Eintrag](url:einkauf:katalog_neu) einen Eintrag anlegen. Beim Artikel und beim Lieferanten in den Stammdaten führt der Link „Lieferantenkatalog“ direkt zur passenden Liste.
3. Staffeln stehen unten im Formular. Eine Staffel gilt ab der angegebenen Menge in Bestelleinheit.

## Preisliste importieren (CSV)
1. [Preisliste importieren](url:einkauf:katalog_import) öffnen, den Lieferanten und die CSV-Datei wählen.
2. Die **Vorschau** zeigt neue und geänderte Einträge sowie einen **Fehlerbericht** mit Zeilennummern. Artikel mit fehlerhaften Zeilen werden komplett übersprungen.
3. Mit **Übernehmen** speichern. Große Dateien (über 2.000 Zeilen) werden im Hintergrund importiert. Ergebnis und Fehlerbericht finden Sie dann unter „Meine Aufträge“.

Pflichtspalten sind `artikelnummer` (oder die bekannte `lieferanten_artikelnummer`) und `preis`. Mehrere Zeilen mit `ab_menge` bilden die Staffeln. Liefert die Datei einen neuen `gueltig_ab`, endet der bisherige offene Eintrag automatisch am Vortag.

## In der Bestellung
- Im Feld **Aus dem Lieferantenkatalog übernehmen** suchen Sie im Katalog des gewählten Lieferanten. Ein Klick füllt die nächste freie Zeile mit Artikel, Lieferanten-Artikelnummer, Bezeichnung, Einheit, Staffelpreis und Liefertermin (heute + Lieferzeit). Als Menge wird die Mindestmenge vorgeschlagen.
- Wenn Sie die Menge ändern, wird der Staffelpreis neu ermittelt. Ein von Hand eingegebener Preis bleibt stehen.
- Unterschreitet eine Menge die Mindestmenge oder passt sie nicht zur Verpackungseinheit, erscheint ein Hinweis. Sie können trotzdem speichern.
- Nur Katalogpreise in EUR werden übernommen. Bei Fremdwährung bleibt der Einkaufspreis aus dem Artikelstamm.

> Änderungen im Katalog wirken nur auf neue Positionen und Entwürfe. Freigegebene Bestellungen behalten ihre Preise unverändert (GoBD).
