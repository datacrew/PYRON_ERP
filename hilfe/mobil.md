---
titel: Mobile Nutzung, Scannen und Freigaben
bereich: Allgemein
seiten: core:freigaben, core:offline
stichworte: Smartphone, Tablet, mobil, Handy, Scannen, Kamera, Barcode, QR-Code, Handscanner, Freigaben, App, Startbildschirm, PWA, offline
reihenfolge: 4
---
Das ERP lässt sich auf Smartphone und Tablet im Browser bedienen. Unter 768 px Breite erscheint unten eine **Navigationsleiste** mit den wichtigsten Wegen: **Übersicht**, **Scannen**, **Terminal** (mit Recht auf das BDE-Terminal), **Freigaben** (mit mindestens einem Freigaberecht) und **Menü** für alle weiteren Module.

## Bedienung auf kleinen Bildschirmen
- Schaltflächen und Eingabefelder sind mindestens 44 px hoch und lassen sich gut mit dem Finger treffen.
- In den kritischen Abläufen (Wareneingang, Tourstopps, Kommissionierung, Bankumsätze, laufende Arbeitsgänge) werden Tabellen als **Karten** angezeigt: je Zeile eine Karte, die Spaltennamen stehen vor den Werten.
- Andere breite Tabellen lassen sich innerhalb ihres Rahmens seitlich wischen. In der Akkordauswertung bleibt die Spalte „Mitarbeiter“ dabei stehen.
- Beim Wareneingang bleibt der Knopf **Wareneingang buchen** unten sichtbar.

## Scannen
Über **Scannen** in der unteren Leiste (oder [Suche im Scan-Modus](url:core:suche)) einen Code scannen oder eintippen. Gefunden werden Artikel, Chargen und Seriennummern, Belege, Bestellungen, Wareneingänge, Lieferscheine, Touren und Fertigungsaufträge. Ist der Code eindeutig, öffnet sich der Datensatz direkt, sonst erscheint eine Trefferliste. Ein Chargen- oder Seriennummern-Code führt direkt auf die [Chargen-Detailseite](hilfe:chargen).

- **Handscanner** (USB/Bluetooth) arbeiten wie eine Tastatur: Feld antippen, scannen, fertig.
- **Kamera**: Neben dem Feld erscheint ein Kamera-Knopf, wenn Browser und Verbindung es erlauben (HTTPS, z. B. Chrome oder Edge unter Android). Auf Geräten ohne Kamera-Scan, etwa iPhone/iPad mit Safari, bleibt der Knopf ausgeblendet. Dann Handscanner oder Tastatur verwenden.
- Im [Stempel-Terminal](url:produktion:terminal) gibt es den Kamera-Knopf für Ausweis und Laufkarte. Nach dem Ausweis springt der Fokus zum Arbeitsgang-Code, nach dem Code wird automatisch gebucht (siehe [Stempel-Terminal](hilfe:terminal)).
- Im [Wareneingang](url:wareneingang:index) öffnet das Scan-Feld Bestellung, Lieferschein oder Charge.

## Freigaben
Die Seite [Freigaben](url:core:freigaben) sammelt alles, was auf Ihre Freigabe wartet: Belege, Bestellungen und Fertigungsaufträge im Entwurf, geplante Touren, offene Qualitätsprüfungen, erfasste Eingangsrechnungen, nicht festgeschriebene Buchungen, Zahlungsläufe im Entwurf und zu prüfende Dokumente. Sie sehen nur Bereiche, für die Sie das Recht **Freigeben** haben. Ganz vorn stehen die Stufen aus [Freigabeketten](url:workflows:index), für die Sie als Genehmiger eingetragen sind (unabhängig vom Freigaberecht). Freigegeben wird auf der jeweiligen Detailseite. Dort gelten alle bisherigen Prüfungen.

## Als App auf dem Startbildschirm
Im Browsermenü **Zum Startbildschirm hinzufügen** bzw. **App installieren** wählen. Das ERP öffnet sich dann ohne Adressleiste. Dafür ist eine HTTPS-Verbindung nötig.

**Ohne Verbindung** erscheint nur ein Hinweis. Eingaben werden **nicht offline gespeichert**. Buchungen, Stempelungen und Freigaben sind erst wieder möglich, wenn die Verbindung steht. So bleibt jede Buchung nachvollziehbar am Server (GoBD).
