---
titel: Chargen, Seriennummern und Rückverfolgung
bereich: Einkauf & Logistik
modul: lager
seiten: lager:charge_liste, lager:charge_detail, lager:charge_rueckruf, lager:charge_bearbeiten, lager:charge_neu
stichworte: Charge, Seriennummer, MHD, Verfallsdatum, Haltbarkeit, FEFO, Sperre, Qualität, Rückverfolgung, Rückruf, Rückrufliste, Lieferantencharge
reihenfolge: 41
---
Chargen und Seriennummern machen sichtbar, **woher** ein Artikel stammt und **wohin** er gegangen ist – vom Lieferanten über die Fertigung bis zum Kunden. Grundlage sind ausschließlich die vorhandenen Buchungen (Wareneingang, Materialentnahme, Fertigmeldung, Lieferschein, Lagerbuchung); nichts wird nachträglich verändert.

## Artikel einrichten
Im [Artikelstamm](url:stammdaten:artikel_liste) gibt es drei Kennzeichen:
- **Chargenpflicht** – jeder Zugang braucht eine Chargennummer.
- **Seriennummernpflicht** – jedes Stück erhält eine eigene Nummer. Jede Bewegung umfasst genau **1 Einheit**, eine Seriennummer kann nicht zweimal am Lager sein.
- **MHD-Pflicht** – beim Zugang muss ein Mindesthaltbarkeits- bzw. Verfallsdatum angegeben werden. Die **Mindestrestlaufzeit (Tage)** legt fest, wie lange eine Charge bei der Auslieferung noch haltbar sein muss.

Seriennummern- und MHD-Pflicht schalten die Chargenpflicht automatisch mit ein.

## Erfassen
- **Wareneingang:** Feld „Charge / Seriennr.“ und MHD. Bei Seriennummern mehrere Nummern durch Komma, Leerzeichen oder Zeilenumbruch trennen (oder nacheinander scannen) – die Anzahl muss der Menge entsprechen.
- **Fertigmeldung:** Charge bzw. Seriennummern und MHD angeben. Bleiben die Seriennummern leer, vergibt das System je Stück eine Nummer aus dem Nummernkreis.
- **Lagerbuchung und Umbuchung:** Feld „Charge / Seriennummer“, auf dem Smartphone mit dem Kamera-Knopf scannbar.
- **Lieferschein und Materialentnahme:** Ohne Vorgabe wählt das System die Charge nach **FEFO** (kürzestes MHD zuerst, ohne MHD die älteste Charge).

## FEFO und Haltbarkeit
Gesperrte Chargen werden nie automatisch vorgeschlagen. Bei der Auslieferung werden außerdem abgelaufene Chargen und Chargen unterhalb der Mindestrestlaufzeit ausgelassen. In der Materialentnahme sind abgelaufene Chargen markiert und nur bewusst manuell wählbar. Der Bericht „Chargen mit MHD-Ablauf“ unter [Berichte](url:reporting:index) zeigt bald ablaufende Bestände.

## Chargen sperren (Qualität)
Auf der Chargen-Detailseite sperrt **Sperren** (Recht Lager „Freigeben“) eine Charge mit Pflicht-Begründung. Der Bestand bleibt, wo er ist, aber:
- Abgänge aus dem freien Bestand (Lieferschein, Materialentnahme, manueller Abgang) werden abgelehnt,
- eine Umbuchung vom Sperrbestand in den freien Bestand ist nicht möglich.

Zugänge, Platzumbuchungen, Abgänge aus dem Sperrbestand (z. B. Verschrottung) und Inventur bleiben erlaubt. Jede Sperre und Freigabe steht unveränderlich im **Chargenprotokoll**. Der Bericht „Gesperrte Chargen / Seriennummern“ listet alle gesperrten Chargen mit Restbestand.

## Rückverfolgung
Die Detailseite zeigt zwei Bäume:
- **Rückwärts (Herkunft):** Wareneingang mit Lieferant und Lieferantencharge; bei eigener Fertigung der Fertigungsauftrag und die verbrauchten Material-Chargen – über mehrere Stufen.
- **Vorwärts (Verwendung):** Lieferscheine mit Kunden, Fertigungsaufträge, in die die Charge eingeflossen ist, die daraus entstandenen Chargen und aktuelle Restbestände.

Links auf Belege anderer Module erscheinen nur mit Leserecht auf das jeweilige Modul.

## Rückrufliste
**Rückrufliste** auf der Detailseite fasst alle betroffenen Kunden-Lieferungen (auch aus Folgeprodukten) und Restbestände zusammen – als Seite, **PDF** zum Versand oder **CSV** für Excel bzw. Serienbriefe.

## Scannen
Ein gescannter Chargen- oder Seriennummern-Code in der [Suche im Scan-Modus](url:core:suche) öffnet direkt die Chargen-Detailseite (siehe [Mobile Nutzung](hilfe:mobil)). Alle Chargen: [Chargenliste](url:lager:charge_liste).
