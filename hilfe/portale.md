---
titel: Kunden- und Lieferantenportal
bereich: Dokumente & Kommunikation
modul: portale
seiten: portale:*
stichworte: Portal, Kundenportal, Lieferantenportal, Portalbenutzer, Portalzugang, Einladung, Passwort zurücksetzen, Selfservice, Self-Service, Belegeinsicht, Beleg-Download, PDF, Archiv, Rechnung, Lieferschein, Auftragsbestätigung, Angebot, Auftragsstatus, Lieferstatus, Sendungsverfolgung, offene Posten, Bestellbestätigung, Lieferantenbestätigung, Liefertermin, Terminrückmeldung, Auftragsbestätigung des Lieferanten, Sperren, Kontosperre, Fehlversuche, Rate-Limit, Sitzung, Zugriffsprotokoll, Datensatztrennung, GoBD, Reverse Proxy, Subdomain
reihenfolge: 53
---
Über das **Kunden-/Lieferantenportal** unter `/portal/` sehen Ihre Kunden ihre eigenen Belege, Aufträge und offenen Posten ein, und Ihre Lieferanten bestätigen Bestellungen bzw. melden Liefertermine zurück. Portalbenutzer sind **eigene Zugänge** – keine ERP-Benutzer: Sie haben **keinerlei Zugriff auf das interne ERP** und sehen ausschließlich Daten des eigenen Geschäftspartners. Hier unter **Portale** verwalten Sie die Zugänge, übernehmen Lieferantenbestätigungen und sehen das Zugriffsprotokoll.

## Wer darf was?

| Recht im Modul „Portale" | Erlaubt | Standardprofile |
|---|---|---|
| Lesen | Übersicht, Portalbenutzer, Bestätigungen und Zugriffsprotokoll ansehen | Leitung, Buchhaltung, Nur Lesen und alle unten genannten |
| Anlegen | Portalbenutzer anlegen und einladen | Portalverwaltung, Sachbearbeiter Einkauf, Vertrieb |
| Ändern | Portalbenutzer bearbeiten, Einladung/Rücksetz-Link erneut senden, sperren, entsperren | Portalverwaltung, Sachbearbeiter Einkauf, Vertrieb |
| Freigeben | Lieferantenbestätigungen übernehmen oder nicht übernehmen | Portalverwaltung, Sachbearbeiter Einkauf |
| Löschen | Portalbenutzer endgültig deaktivieren | Portalverwaltung |

## Portalrollen

| Rolle | Sieht im Portal |
|---|---|
| Kunde | eigene Angebote, Auftragsbestätigungen, Lieferscheine, Rechnungen und Gutschriften (als archiviertes PDF), Aufträge mit Liefer- und Sendungsstatus |
| Kunde mit Buchhaltung | zusätzlich die **offenen Posten** (nur lesen) |
| Lieferant | eigene Bestellungen; kann Bestellungen bestätigen, abweichende Liefertermine (gesamt oder je Position) melden oder ablehnen |

Die Rolle passt immer zum Geschäftspartner (Kundenrolle nur für Kunden, Lieferantenrolle nur für Lieferanten). Ein Wechsel zwischen Kunden- und Lieferantenrolle ist nicht möglich – dafür einen neuen Portalbenutzer anlegen.

## Portalbenutzer anlegen und einladen

1. Unter [Portalbenutzer](url:portale:benutzer) auf **Neuer Portalbenutzer** klicken, Geschäftspartner, E-Mail (= Anmeldename), Name und Rolle wählen.
2. Mit **Einladung senden** erhält der Benutzer einen **Einmal-Link** per E-Mail (gültig 7 Tage, `ERP_PORTAL_EINLADUNG_TAGE`), über den er sein Passwort selbst festlegt (mindestens 10 Zeichen, die Passwortregeln des ERP gelten).
3. Kann die E-Mail nicht versendet werden, wird der Link **einmalig** angezeigt – bitte sicher übermitteln. In der Datenbank steht nur der SHA-256-Hash des Links.

Hat der Benutzer sein Passwort vergessen, nutzt er **Passwort vergessen** auf der Anmeldeseite (Link 2 Stunden gültig, `ERP_PORTAL_RESET_STUNDEN`), oder Sie senden unter dem Benutzer **Link senden**.

## Sicherheit: Sitzung, Sperre, Rate-Limit

- **Eigene Sitzung:** eigenes Cookie nur für `/portal/`; eine ERP-Anmeldung gilt im Portal nicht und umgekehrt.
- **Sitzungsende** nach 30 Minuten Leerlauf (`ERP_PORTAL_SITZUNG_MINUTEN`) bzw. spätestens nach 8 Stunden (`ERP_PORTAL_SITZUNG_MAX_STUNDEN`). **Sperren, Deaktivieren, Passwortwechsel** und eine Änderung von E-Mail/Rolle beenden alle laufenden Sitzungen sofort.
- **Kontosperre:** nach 5 Fehlversuchen in Folge (`ERP_PORTAL_MAX_FEHLVERSUCHE`) ist der Zugang 15 Minuten gesperrt (`ERP_PORTAL_SPERRE_MINUTEN`); **Entsperren** hebt das sofort auf.
- **Rate-Limit je IP-Adresse:** ab 20 Fehlversuchen in 15 Minuten (`ERP_PORTAL_MAX_FEHLVERSUCHE_IP`, `ERP_PORTAL_IP_FENSTER_MINUTEN`) werden weitere Anmeldungen und Rücksetz-Anfragen von dieser Adresse abgewiesen (HTTP 429).
- Fehlermeldungen verraten nicht, ob eine E-Mail-Adresse bekannt ist.

## Lieferantenbestätigungen

Bestätigt ein Lieferant im Portal eine Bestellung, entsteht eine **Lieferantenbestätigung** (Nummer LB-…). Die **Bestellung selbst bleibt unverändert**. Unter [Bestätigungen](url:portale:bestaetigungen) sehen Sie die Rückmeldung neben den Bestellpositionen:

- **Übernehmen** (Recht „Freigeben") setzt die bestätigten Liefertermine in den offenen Positionen (je Position oder Gesamttermin) und trägt die Auftragsnummer des Lieferanten als Referenz ein, falls diese leer ist.
- **Nicht übernehmen** dokumentiert mit Vermerk, dass die Rückmeldung intern anders geklärt wird. Ablehnungen des Lieferanten können nur so abgeschlossen werden.

Neue Bestätigungen erscheinen für Freigabeberechtigte als Hinweis auf der Startseite.

## GoBD und Zugriffsprotokoll

Das Portal **liest Belege nur**: angezeigt werden ausschließlich festgeschriebene bzw. stornierte Belege, und der Download liefert genau das **archivierte PDF**, nachdem es gegen die archivierte SHA-256-Prüfsumme geprüft wurde (bei Abweichung wird nichts ausgeliefert). Jede Anmeldung, jeder Fehlversuch, jede Ansicht, jeder Download, jeder verweigerte Zugriff auf fremde Daten und jede Verwaltungsaktion steht im [Zugriffsprotokoll](url:portale:protokoll). Protokoll und Lieferantenbestätigungen sind in der Datenbank gegen Änderung und Löschung geschützt, Portalbenutzer können nicht gelöscht, nur deaktiviert werden. `erp_pruefen` kontrolliert die Schutz-Trigger.

## Portal über eigene Adresse

Das Portal kann über den Reverse Proxy zusätzlich unter einer eigenen Subdomain (z. B. `portal.firma.de`) erreichbar gemacht werden; Links in E-Mails verwenden dann `ERP_PORTAL_BASIS_URL`. Details stehen in der Installationsanleitung (Abschnitt Kunden-/Lieferantenportal).

## REST-API

Unter `/api/v1/portale/` stehen für die **interne Verwaltung** `benutzer/` (Aktionen `einladen`, `sperren`, `entsperren`, `deaktivieren`), `bestaetigungen/` (Aktionen `uebernehmen`, `verwerfen`), `protokoll/` und `kennzahlen/` bereit – mit denselben Rechten wie in der Oberfläche. Portalbenutzer haben keinen API-Zugang. Passwort-Hashes und Tokens werden nie ausgegeben; fachliche Fehler liefern **409** mit `{"fehler": ...}`.
