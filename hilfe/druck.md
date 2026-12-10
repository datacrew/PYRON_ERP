---
titel: Drucken & Druckerverwaltung (CUPS)
bereich: Verwaltung
modul: druck
seiten: druck:*
stichworte: Drucken, Drucker, Druckerverwaltung, CUPS, Druckserver, Warteschlange, Druckauftrag, Druckregel, Standarddrucker, Lieferschein drucken, Rechnung drucken, Mahnung drucken, Kopien, Schacht, Papierfach, Papierformat, Duplex, Etikettendrucker, Zebra, ZPL, Raw, Testseite, Druckprotokoll, lp, lpstat, pycups, GoBD
reihenfolge: 92
---
Mit dem Modul **Drucken** senden Sie Lieferscheine, Rechnungen und Mahnungen direkt aus PYRON an einen Drucker – ohne PDF herunterzuladen. Gedruckt wird über einen **CUPS-Druckserver** (Linux-Standard). Ist kein Druckserver eingerichtet, bleibt alles wie bisher: Belege werden als PDF geöffnet und lokal gedruckt, die Schaltfläche **Drucken** erscheint dann nicht.

## Drucken

Die Schaltfläche **Drucken** finden Sie neben dem PDF-Knopf

* in der **Belegansicht** (Rechnung, Gutschrift, Lieferschein und alle anderen Belege),
* im **Lieferschein** (Vertrieb → Lieferscheine),
* bei jeder Mahnung im **Mahnlauf** (Finanzen → Mahnwesen).

Im Druckdialog ist der **Standarddrucker** laut Druckregel vorbelegt. Sie können einen anderen Drucker, die **Kopienzahl** (1–99) und einen **Schacht** wählen. Nach „Jetzt drucken“ kehren Sie zum Beleg zurück; die Meldung zeigt, ob der Auftrag gesendet wurde.

Die Schaltfläche erscheint nur, wenn (1) ein Druckserver eingerichtet ist, (2) mindestens ein aktiver Drucker existiert und (3) Sie das Recht **Drucken** (Modul „Drucken & Druckerverwaltung“, Aktion *anlegen*) besitzen. Zusätzlich brauchen Sie Leserecht auf den Beleg bzw. das Mahnwesen.

## Druckaufträge

Unter **Drucken → Druckaufträge** sehen Sie alle Aufträge mit Filter nach Status, Belegart, Drucker und „nur meine“.

| Status | Bedeutung |
|---|---|
| Wartend | angelegt, wartet auf den Versand durch die Job-Queue |
| Gesendet | vom CUPS-Server angenommen, wird gedruckt |
| Gedruckt | CUPS meldet den Auftrag als abgeschlossen |
| Fehler | Druckserver nicht erreichbar, Warteschlange unbekannt oder Auftrag abgewiesen – Meldung steht am Auftrag |
| Abgebrochen | von einem Benutzer oder im CUPS abgebrochen |

* **Wiederholen** – fehlerhafte oder abgebrochene Aufträge erneut senden (dieselbe Druckdatei).
* **Abbrechen** – wartende Aufträge werden aus der Job-Queue genommen, gesendete im CUPS gelöscht.
* Eigene Aufträge steuern Sie mit dem Recht *anlegen*, Aufträge anderer nur mit *aendern* (Druckerverwaltung).
* **Druckdatei** – genau die Datei, die an den Drucker ging (mit SHA-256-Prüfsumme).

Der Status gesendeter Aufträge wird alle 2 Minuten vom Job **„Druckstatus abgleichen“** beim CUPS-Server abgefragt (Verwaltung → Hintergrundjobs → Zeitpläne) und beim Öffnen eines Auftrags sofort.

Versendet wird über die **Job-Queue**. Läuft kein Worker, sendet PYRON sofort im Request (Einstellung `ERP_DRUCK_SOFORT=auto`), damit Drucken auch ohne Worker funktioniert.

## Drucker einrichten

Voraussetzung: Die Warteschlange ist im CUPS-Server eingerichtet (Treiber, Anschluss – das macht der Administrator, z. B. über `http://druckserver:631`). PYRON verwaltet keine Treiber.

1. **Drucken → Drucker → Aus CUPS übernehmen** legt alle Warteschlangen des Servers als *inaktive* Drucker an – oder **Neuer Drucker** von Hand.
2. Bezeichnung, **CUPS-Warteschlange** (exakt wie in `lpstat -p`), Standort, **Papierformat**, **Schacht** (CUPS-Option *InputSlot*, z. B. `Tray2`) und **Beidseitig** pflegen, **aktiv** setzen.
3. **Prüfen** fragt den Status ab (Bereit, Druckt, Angehalten, Nicht erreichbar).
4. **Testseite** druckt eine A4-Testseite (bei Raw-Druckern ein ZPL-Testetikett).

Drucker mit Aufträgen können nicht gelöscht werden – deaktivieren Sie sie stattdessen.

### Etikettendrucker (Raw/ZPL)

Für Zebra- und ähnliche Etikettendrucker setzen Sie **Raw-Druck (ZPL/EPL)**. Die Daten gehen dann unverändert an den Drucker (CUPS-Option `raw`); PDFs werden auf Raw-Druckern abgelehnt. Raw-Druck ist für den Etiketten-Designer vorbereitet; die Testseite sendet ein ZPL-Testetikett mit Barcode.

## Druckregeln (Standarddrucker)

Unter **Drucken → Druckregeln** legen Sie je **Belegart** (Lieferschein, Rechnung, Mahnung, Etikett, Sonstige) den Standarddrucker mit Kopienzahl und optional Schacht fest (z. B. Rechnungen 2 Kopien aus `Tray1` mit Briefpapier).

* Eine Regel **ohne Benutzer** gilt für alle.
* Eine Regel **mit Benutzer** überschreibt den Standard für diesen Benutzer (z. B. Lieferscheine von Frau Weber auf den Drucker im Lager).
* Fehlt eine Regel, gilt die Regel **Sonstige**. Gutschriften werden wie Rechnungen behandelt; Angebote, Aufträge, Bestellungen u. a. wie „Sonstige“.

## Druckprotokoll und GoBD

Jeder Schritt – Druck angefordert, gesendet, gedruckt, Fehler, abgebrochen, wiederholt sowie Änderungen an Druckern und Regeln – wird mit **Benutzer und Zeitpunkt** im **Druckprotokoll** festgehalten. Das Protokoll ist eine reine Anfügetabelle (Datenbank-Trigger, geprüft von `erp_pruefen`).

Archivierte Belege werden beim Drucken **nur gelesen**: Für festgeschriebene Belege wird das archivierte Original-PDF unverändert gesendet (die Prüfsumme der Druckdatei entspricht dem Archiv). Ein Druck verändert keinen Beleg.

## Rechte

| Aktion | erlaubt |
|---|---|
| lesen | Drucker, Regeln, Aufträge und Protokoll ansehen, Druckdatei öffnen |
| anlegen | drucken, eigene Aufträge wiederholen/abbrechen |
| aendern | Drucker und Druckregeln pflegen, Status prüfen, Testseite, CUPS-Import, fremde Aufträge steuern |
| loeschen | Drucker ohne Aufträge und Druckregeln löschen |

Die Standardprofile geben Leitung, Vertrieb, Einkauf, Lager, Produktion und Buchhaltung *lesen* und *anlegen*; die Druckerverwaltung (*aendern*, *loeschen*) hat der Administrator.

## Einrichtung durch den Administrator

| Einstellung | Bedeutung |
|---|---|
| `ERP_DRUCK_ADAPTER` | `auto` (Standard: pycups, sonst `lp`, sonst aus), `pycups`, `lp` oder `aus` |
| `ERP_DRUCK_CUPS_SERVER` | CUPS-Server, z. B. `druckserver.firma.local:631`; leer = lokal |
| `ERP_DRUCK_SOFORT` | `auto` (Standard), `ja` (immer im Request senden), `nein` (immer über den Worker) |
| `ERP_DRUCK_TIMEOUT` | Zeitlimit für CUPS-Aufrufe in Sekunden (Standard 30) |

Details zur Installation (Paket `cups-client`, optional `pycups`) stehen in `deploy/INSTALLATION.md`, Abschnitt „Drucken über CUPS“.
