---
titel: Retouren / RMA (Kundenreklamationen)
bereich: Vertrieb
modul: rma
seiten: rma:*
stichworte: Retoure, RMA, Rücksendung, Kundenreklamation, Reklamation, Gewährleistung, Kulanz, Sperrbestand, Sperrlager, Quarantäne, Befund, Verschrottung, Nacharbeit, Reparatur, Ersatzlieferung, Gutschrift, Regress, Lieferantenreklamation, Retourenschein, Rückgabequote, Rückgabegrund
reihenfolge: 62
---
Mit dem Modul **Retouren (RMA)** bearbeiten Sie Kundenreklamationen vom Antrag bis zur Gutschrift: Jede Rücksendung bekommt eine **RMA-Nummer** (RMA-JJJJ-NNNNN), wird genehmigt, beim Eingang in den **Sperrbestand** gebucht, geprüft, je Position entschieden und mit einer Gutschrift, Ersatzlieferung, Reparatur oder Ablehnung erledigt. Jeder Schritt steht im unveränderbaren Protokoll.

## Ablauf

| Schritt | Status danach | Wer (Recht im Modul „Retouren“) | Was passiert |
|---|---|---|---|
| Antrag erfassen | Angelegt | Anlegen | RMA-Nummer, Positionen mit Menge, Charge/Seriennummer und Grund |
| Genehmigen / Ablehnen | Genehmigt / Abgelehnt | Freigeben | optional über eine Freigabekette „Retourengenehmigung (RMA)“ |
| Wareneingang buchen | Eingegangen | Anlegen | Zugang in den **Sperrbestand** des Retourenlagers |
| Befund erfassen | – | Anlegen | Prüfergebnis je Position |
| Prüfung abschließen | Geprüft | Ändern | Entscheidung je Position mit Lagerbuchung |
| Erledigen | Erledigt | Ändern | Gutschrift, Ersatzlieferung, Reparatur oder Ablehnung |
| Stornieren | Storniert | Löschen | nur vor dem Wareneingang; Retouren werden nie gelöscht |

Anlegen, Genehmigen und Entscheiden sind bewusst getrennte Rechte. In den Standardprofilen dürfen **Vertrieb** Anträge anlegen und stornieren, **Lager** Anträge anlegen und den Wareneingang buchen, **Leitung** genehmigen und entscheiden.

## Retoure anlegen

Am besten direkt am Lieferschein: **Vertrieb → Lieferschein → Retoure anlegen**. Alternativ unter **Retouren → Neue Retoure** die Lieferscheinnummer eingeben. Dann werden Kunde, Auftrag, Rechnung, Lieferdatum, Chargen/Seriennummern und Preise übernommen; Sie tragen nur die **Rückgabemenge** und den **Grund** je Position ein. Mehr als geliefert (abzüglich früherer Retouren) lässt sich nicht zurückgeben.

Ohne Lieferschein wählen Sie den Kunden und erfassen Artikelnummer, Charge/Seriennummer und Menge frei. Bei chargen- oder seriennummernpflichtigen Artikeln ist die Charge bzw. Seriennummer Pflicht (Rückverfolgung), bei Seriennummern je Position genau 1 Stück.

**Gewährleistung:** Aus dem Lieferdatum wird das Ende der Gewährleistung berechnet (Standard 24 Monate, Einstellung `ERP_RMA_GEWAEHRLEISTUNG_MONATE`). Liegt der Antrag danach, wird die Retoure als **Kulanz** gekennzeichnet – sie kann trotzdem bearbeitet werden.

## Retourenschein und RMA-Beleg

Auf der Detailseite erzeugen Sie zwei PDFs, jeweils auch direkt über **Drucken** (Druckmodul, Druckregel für Belegart „Sonstige“):

* **Retourenschein** – für den Kunden: RMA-Nummer als Barcode (Code 128) und QR-Code, Positionen, Rücksendeadresse. Vor der Genehmigung steht darauf der Hinweis, die Ware noch nicht zu senden.
* **RMA-Beleg** – interner Vorgangsbeleg mit Befund, Entscheidung, Gutschrift bzw. Ersatzauftrag und Unterschriftsfeldern.

## Wareneingang und Prüfung

Die zurückgesandte Ware wird immer in den **Sperrbestand** gebucht (Retourenlager = Einstellung `ERP_RMA_LAGERORT`, sonst das Versandlager). Sie ist damit nicht verfügbar, bis entschieden ist. Die Lagerbewegungen tragen die Quelle **rma** und die RMA-Nummer – im Lagerjournal sehen Sie alle Retourenbuchungen.

Je Position wählen Sie die **Entscheidung**:

| Entscheidung | Lagerbuchung |
|---|---|
| Zurück an Lager (freier Bestand) | Umbuchung Sperrbestand → freier Bestand |
| Sperrlager / Quarantäne | keine – bleibt gesperrt |
| Nacharbeit / Reparatur | keine – bleibt gesperrt bis zur Erledigung „Reparatur“ |
| Verschrottung | Abgang aus dem Sperrbestand |
| Rücksendung an Lieferant (Regress) | **Lieferantenreklamation** in Lieferantenqualität + Abgang |
| Rücksendung an Kunden (unverändert) | Abgang; die Position wird nicht gutgeschrieben |

Für den Regress wird der Lieferant der Charge bzw. der Hauptlieferant des Artikels vorgeschlagen. Die entstehende Lieferantenreklamation (Forderung „Gutschrift“) ist mit der Retourenposition verknüpft.

## Erledigung

* **Gutschrift** – über den normalen Belegweg als Rechnungskorrektur zur Rechnung des Lieferscheins: festgeschrieben (Hashkette), ZUGFeRD-PDF im Archiv, automatische Fibu-Buchung (Erlösminderung, negativer offener Posten). Voraussetzung: Der Lieferschein ist berechnet.
* **Ersatzlieferung** – legt einen neuen Kundenauftrag zum Preis 0 an; die Lieferung läuft danach wie gewohnt über Vertrieb → Auftrag.
* **Reparatur** – die Positionen mit „Nacharbeit“ gehen an den Kunden zurück (Abgang aus dem Sperrbestand).
* **Ablehnung** – mit Pflichtbegründung.

Optional erfassen Sie die **Kosten** (Fracht, Prüfung, Reparatur) – sie fließen in die Auswertung ein.

## Auswertung

**Retouren → Auswertung** zeigt für einen Zeitraum (Standard: 12 Monate) die Rückgabequote (retournierte / gelieferte Menge), Gutschriften und Kosten sowie Tabellen je Grund, Kunde und Artikel. Dieselben Zahlen gibt es als Berichte **rma.quote_artikel**, **rma.quote_kunde** und **rma.gruende** (mit Export) und auf dem Dashboard das Widget **Retouren (RMA)**.

## Grenzen

* Kein Kunden-Selbstservice (Kundenportal) – Anträge erfasst der Innendienst.
* Ein Rücksendeetikett-Kontext im Etikettenmodul und der automatische E-Mail-Versand des Retourenscheins sind geplant; bis dahin den Retourenschein als PDF über das Postfach senden.
* Die REST-API steht unter `/api/v1/rma/` zur Verfügung.
