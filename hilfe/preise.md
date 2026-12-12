---
titel: Preise, Staffeln und Rabattmatrix
bereich: Vertrieb
modul: preise
seiten: preise:*
stichworte: Preis, Preisliste, Preisfindung, Preisherkunft, Staffel, Staffelpreis, Mengenstaffel, ab Menge, Rabatt, Rabattmatrix, Kundengruppe, Artikelgruppe, Kundenpreis, Nettopreisliste, Priorität, Gültigkeit, gültig ab, gültig bis, Listenpreis, Preisauskunft, Preisprotokoll, Preisverantwortlicher
reihenfolge: 23
---
Unter **Preise** pflegen Sie **Preislisten** mit Gültigkeit und **Mengenstaffeln**, die **Rabattmatrix** nach Kunden- und Artikelgruppen sowie die Gruppen selbst. Angebote, Aufträge und Verkaufsbelege ermitteln Preis und Rabatt automatisch und zeigen bei jeder Position die **Preisherkunft** an (z. B. „Preisliste PL-HANDEL (Kundengruppe HANDEL) ab 10 · Rabattmatrix …").

## Wer darf was?

| Recht im Modul „Preise" | Erlaubt | Standardprofile |
|---|---|---|
| lesen | Preisauskunft, Preislisten, Rabattmatrix, Protokoll ansehen | Vertrieb, Preisverantwortlicher, Leitung |
| anlegen | Preislisten, Staffelpreise, Rabattregeln, Gruppen, Zuordnungen anlegen | Preisverantwortlicher, Leitung |
| aendern | bestehende Preise und Regeln ändern | Preisverantwortlicher, Leitung |
| loeschen | Staffelpreise, Rabattregeln, Zuordnungen löschen | Preisverantwortlicher, Leitung |

Die **Preispflege ist von der Belegerfassung getrennt**: Wer Angebote oder Aufträge erfasst, braucht kein Recht im Modul „Preise". Auch die **Kundenpreise** (Vertrieb → Kundenpreise) werden über das Modul „Preise" berechtigt.

## Preisfindungsreihenfolge

Der **Preis** kommt von der ersten Ebene mit Treffer. Auf jeder Ebene zählt nur, was am **Belegdatum** gültig und aktiv ist, und es gilt die höchste erreichte **Staffel** („ab Menge" ≤ bestellte Menge):

1. **Kundenpreis des Kunden** (Vertrieb → Kundenpreise mit Kunde)
2. **Preisliste des Kunden**
3. **Preisliste der Kundengruppe** des Kunden
4. **Preisliste für alle Kunden** (ohne Kunde und Kundengruppe)
5. **Allgemeine Staffel** (Kundenpreis ohne Kunde)
6. **Listenpreis** des Artikels (Verkaufspreis im Artikelstamm)

Sind auf einer Ebene mehrere Preislisten gültig, gewinnt die **kleinere Priorität**, bei gleicher Priorität die Liste mit dem späteren „gültig ab".

Der **Rabatt** wird **nicht kumuliert** – es gilt genau einer:

* Preis aus einem **Kundenpreis** (Ebene 1 oder 5): dessen Rabatt %. Die Rabattmatrix wird nicht angewendet.
* Preis aus einer **Nettopreisliste** („Rabattmatrix anwenden" ausgeschaltet): kein Rabatt.
* Sonst die **spezifischste Regel der Rabattmatrix** in dieser Reihenfolge:
  Kunde × Artikel → Kunde × Artikelgruppe → Kunde × alle Artikel → Kundengruppe × Artikel → Kundengruppe × Artikelgruppe → Kundengruppe × alle Artikel → alle Kunden × Artikel → alle Kunden × Artikelgruppe.
  Innerhalb derselben Zelle gewinnt die höchste erreichte Mengenstaffel, danach die zuletzt gültig gewordene Regel.

Die **Preisauskunft** auf der Startseite „Preise" zeigt für Kunde, Artikel, Menge und Stichtag genau dieses Ergebnis mit Herkunft – praktisch zum Prüfen neuer Listen.

## Preislisten und Staffeln

1. **Preise → Preislisten → Neue Preisliste**: Code, Bezeichnung, optional Kunde *oder* Kundengruppe, Gültigkeit, Priorität.
2. In der Liste unter **Staffelpreis hinzufügen** je Artikel einen Preis „ab Menge" erfassen; weitere Staffeln mit höherer Menge ergänzen.
3. „Gültig bis" ist einschließlich: Eine Liste bis 31.12. gilt am 31.12. noch, ab 01.01. nicht mehr.

## Rabattmatrix und Gruppen

* **Gruppen**: Kundengruppen (z. B. HANDEL, OEM) und Artikelgruppen (z. B. ERSATZTEILE) anlegen und Kunden bzw. Artikel zuordnen. Ein Kunde/Artikel gehört höchstens einer Gruppe an.
* **Rabattmatrix → Neue Rabattregel**: Kundenseite (Kunde, Kundengruppe oder leer = alle) × Artikelseite (Artikel, Artikelgruppe oder leer = alle), optional „ab Menge" und Gültigkeit.

## GoBD: Protokoll und festgeschriebene Belege

* Jede Anlage, Änderung und Löschung von Preislisten, Staffelpreisen, Rabattregeln, Zuordnungen und Kundenpreisen wird mit Benutzer, Zeitpunkt sowie Vorher-/Nachher-Werten im **Preisprotokoll** festgehalten. Das Protokoll ist per Datenbank-Trigger **unveränderbar**.
* Preis, Rabatt und Preisherkunft werden beim Erfassen **in die Position kopiert**. Spätere Preisänderungen wirken nur auf neue Positionen – **festgeschriebene Belege behalten ihren Preis**.
* Manuell überschriebene Preise erscheinen als Herkunft „Manuell erfasst".

## Schnittstelle

REST-API unter `/api/v1/preise/` (Preislisten, Positionen, Rabattregeln, Gruppen, Zuordnungen, Protokoll) sowie `GET /api/v1/preise/auskunft/?partner=…&artikel=…&menge=…&datum=…` für die Preisauskunft.
