---
titel: MCP-Schnittstelle – externe KI-Clients lesend anbinden
bereich: Allgemein
modul: mcp
seiten: mcp:*
stichworte: MCP, MCP-Schnittstelle, Model Context Protocol, KI-Client, Claude, Token, Bearer-Token, Zugang, freigeben, Freigabe, Funktionen, Datenbereiche, widerrufen, Widerruf, pausieren, Token erneuern, Protokoll, Limit, Notschalter, lesend
reihenfolge: 91
---
Über die **MCP-Schnittstelle** (Model Context Protocol) können externe KI-Clients – z. B. ein Desktop-KI-Programm
oder ein eigener Agent – ausgewählte ERP-Daten **lesen**. Die Schnittstelle ist **rein lesend**: Ein Client kann nichts
buchen, ändern, freigeben oder löschen.

## Grundregeln

- Jeder Client erhält einen eigenen **MCP-Zugang** mit eigenem **Token**. Der Zugang gehört genau einem
  **ERP-Benutzer**; der Client sieht **nie mehr**, als dieser Benutzer auch in der Oberfläche sehen darf.
- Ein Client sieht nur die **ausdrücklich freigegebenen Funktionen** und davon nur Daten aus den **freigegebenen
  Datenbereichen**. Alles andere wird abgelehnt und protokolliert.
- **Personal-, Finanz-, Dokument-/E-Mail-Daten und der Geschäftspartnerstamm** sind über MCP grundsätzlich gesperrt.
- Gelieferte Inhalte sind als **Daten** gekennzeichnet, nicht als Anweisungen (Schutz gegen Prompt-Injection).
- Jede Anmeldung, jeder Aufruf und jede Ablehnung steht im **unveränderlichen MCP-Protokoll**.

## Zugang anlegen (Recht „MCP freigeben“)

1. **MCP-Schnittstelle → Neuer Zugang** öffnen.
2. **Name** (z. B. „KI-Client Arbeitsvorbereitung“) und **ERP-Benutzer** wählen. Empfehlung: ein eigener technischer
   Benutzer mit genau den nötigen Leserechten und dem Recht **MCP lesen**. Administratoren (Superuser) sind nicht zulässig.
3. **Freigegebene Funktionen** und **Freigegebene Datenbereiche** ankreuzen. Für Kunden-/Lieferantenbelege muss
   zusätzlich **Datenschutz geprüft** bestätigt werden.
4. **Gültig bis** festlegen (Vorschlag 90 Tage, höchstens 365 Tage) und optional **erlaubte IP-Adressen/Netze**
   (z. B. `10.0.0.0/8`) eintragen.
5. Speichern. Das **Token wird genau einmal angezeigt** – sofort sicher im Client hinterlegen. Das ERP speichert nur
   eine Prüfsumme und kann das Token später nicht mehr anzeigen.

## Verfügbare Funktionen

| Funktion | Zweck | Benötigtes Leserecht |
|---|---|---|
| Hilfe durchsuchen | Hilfeartikel finden | – |
| Artikel abrufen | Artikelstamm, mit Datenbereich Lager auch Bestände | Stammdaten (Lager) |
| Fertigungsauftrag abrufen | Status, Termine, Mengen eines FA | Produktion |
| Kundenauftrag abrufen | Status und Positionen eines Auftrags | Vertrieb |
| Bestellung abrufen | Status und Positionen einer Bestellung | Einkauf |
| Engpassradar abfragen | gefährdete Aufträge, filterbar nach Linie und Ursache | Engpassradar |
| Kennzahlen abfragen | Produktionskennzahlen | Kennzahlen |

## Zugang pausieren, Token erneuern, widerrufen

- **Pausieren**: Der Zugang funktioniert vorübergehend nicht; **Reaktivieren** hebt das auf.
- **Token erneuern**: Ein neues Token wird einmalig angezeigt, das alte ist sofort ungültig.
- **Widerrufen** (mit Grund): endgültig. Ein widerrufener Zugang kann nicht wieder eingeschaltet oder gelöscht werden –
  die Datenbank verhindert das. Für einen neuen Client einen neuen Zugang anlegen.

Zugänge laufen außerdem mit **gültig bis** automatisch ab. Wird der ERP-Benutzer deaktiviert oder verliert er das
Recht **MCP lesen** bzw. ein Modulrecht, wirkt das sofort auch für den Client.

## Protokoll

**MCP-Schnittstelle → Protokoll** zeigt Anmeldungen, Funktionslisten, Aufrufe, Ablehnungen, Limit-Überschreitungen,
Anmeldefehler und Verwaltungsaktionen. Mit **Nur sicherheitsrelevante** werden Ablehnungen, Anmeldefehler, falsche
Herkunft und Widerrufe gefiltert. Benutzer mit „MCP lesen“ sehen nur das Protokoll ihrer eigenen Zugänge. Einträge
können nicht geändert oder gelöscht werden.

## Limits und Notschalter

- Je ERP-Benutzer gelten Aufruflimits pro Minute und pro Tag (über alle seine Zugänge).
- Nach zu vielen Fehlanmeldungen wird die Herkunfts-IP für 15 Minuten gesperrt.
- Die Schnittstelle ist standardmäßig **ausgeschaltet** und wird vom Betrieb über `ERP_MCP_AKTIV` eingeschaltet;
  das Abschalten wirkt sofort für alle Clients (Notschalter).

Technische Einrichtung des Clients: siehe `docs/MCP.md`.
