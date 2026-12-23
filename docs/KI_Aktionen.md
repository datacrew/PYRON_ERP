# KI-Entwürfe und freigabepflichtige Aktionen (P6 / Feature B4, `apps/ki_aktionen`)

Die App erzeugt mit einem unter B1 (`apps/ki`) freigegebenen KI-Dienst **Vorschläge** für wiederkehrende Aufgaben
(E-Mail-Entwurf, Zusammenfassung einer Schichtübergabe, Schichtbuch-Eintrag, vorbereiteter Änderungsantrag). Die KI
**schreibt nie selbst**: Jeder Vorschlag wird von einem Menschen geprüft, ggf. bearbeitet, eingereicht und von einer
berechtigten Person **ausdrücklich freigegeben**. Erst dann ruft das ERP den bestehenden **Fachservice** des
Zielmoduls auf – und auch der legt nur **Entwürfe** an. Anwenderhilfe: `hilfe/ki_aktionen.md`, Installation:
`deploy/INSTALLATION.md` Abschnitt 66.

## 1. Abnahmekriterien und Umsetzung

| Agenda B4 | Umsetzung |
|---|---|
| Änderungen vor Ausführung mit vollständigen Auswirkungen anzeigen | Jede Vorschlagsart liefert eine Auswirkungsliste (`Aktionsart.auswirkungen`), die Detailseite zeigt sie vor der Freigabe zusammen mit Zielmodul, nötigen Rechten und Vier-Augen-Hinweis. Die Ausführung nutzt ausschließlich die eingefrorenen, angezeigten Werte. |
| Eine berechtigte Person muss jede Aktion ausdrücklich freigeben | Freigabe nur per POST mit Bestätigung (`bestaetigt=1`); Recht *KI-Entwürfe & Aktionen – freigeben* **und** Fachrecht im Zielmodul; Vier-Augen-Prinzip (Standard an); optional Freigabekette im Workflow-Modul. |
| Buchungen, Zahlungen, Bestellungen, Personalentscheidungen und Löschungen ausgeschlossen | Feste Allowlist (`aktionen.py`); `registrieren()` weist Zielmodule aus `AUSGESCHLOSSENE_MODULE` (Fibu, Belege, Einkauf, Lager, Personal, Lohn, Schichtplanung, Verwaltung, Workflows, KI, MCP, DMS …) ab. Kein Vorschlag wird gelöscht (Modell und Trigger). |
| Inhalte aus Dokumenten/E-Mails erweitern keine Berechtigungen | Art, Zielmodul, Bezüge und Rechte legt der Mensch bzw. der Code fest; die KI darf nur definierte Text- und Auswahlfelder füllen. Eingaben werden als Datenblöcke markiert (Trennzeichen neutralisiert), der Systemprompt untersagt das Befolgen darin enthaltener Anweisungen, zusätzliche Felder und ungültige Auswahlwerte werden verworfen. Rechte werden bei der Ausführung für die **freigebende** Person erneut geprüft. |
| Keine automatischen Schreiboperationen ohne Benutzerfreigabe | Erzeugen schreibt nur in `ki_aktionen_kivorschlag` (eigene Tabelle). Fachdaten entstehen ausschließlich in `dienste.freigeben()`. Tests prüfen, dass vorher weder Schichtbuch-Einträge noch Änderungsanträge noch E-Mails entstehen. |
| Jede durchgeführte Aktion revisionssicher protokolliert | `KiAktionsProtokoll`: hash-verkettet (SHA-256 je Eintrag über Inhalt und Vorgänger), per Trigger nur fortschreibbar; jeder Schritt einschließlich Fehlschlägen und abgewiesener Anfragen. `erp_pruefen` und die Protokollseite prüfen die Kette. |

## 2. Aufbau

| Datei | Inhalt |
|---|---|
| `models.py` | `KiVorschlag` (Nummer `KV-JJJJ-NNNNN`, Art, Status, Eingabe, Vorschlag, Prüfsumme, Entscheidung, Ergebnis), `KiAktionsProtokoll` (Hash-Kette), `KiAktionFehler` |
| `aktionen.py` | Allowlist der Vorschlagsarten (`Aktionsart`, `Feld`), Kontext- und Auswirkungsfunktionen, Ausführung über Fachservices, Anbindung an das Workflow-Modul (`workflow_registrieren`) |
| `dienste.py` | Schalter, Rechte, Limit, Prompt-Aufbau, Antwortprüfung, Lebenszyklus (`erzeugen`, `bearbeiten`, `einreichen`, `freigeben`, `ablehnen`, `verwerfen`), Protokoll und Integritätsprüfung |
| `forms.py`, `views.py`, `urls.py` | Oberfläche unter `/ki-aktionen/` (Übersicht, Neu je Art, Detail mit Aktionen, Protokoll) |
| `migrations/0002_trigger.py` | Trigger `kia_unveraenderlich` (Protokoll) und `kia_vorschlag_schutz` (Vorschlag) |
| `migrations/0003_grunddaten.py` | Nummernkreis `KIVORSCHLAG` |

## 3. Vorschlagsarten

| Code | Erzeugen (zusätzlich zu *anlegen*) | KI-Felder | Datenkategorie (B1) | Freigabe-Fachrecht | Ausführung |
|---|---|---|---|---|---|
| `EMAIL_ENTWURF` | – | Empfänger (Hinweis), Betreff, Text | Dokumente | `postfach.anlegen` | keine – Text und `mailto:`-Link, **kein Versand** (Status *Freigegeben*) |
| `SCHICHT_ZUSAMMENFASSUNG` | `schichtbuch.lesen`, Übergabe sichtbar | Titel, Text | Produktion | `schichtbuch.anlegen` | `schichtbuch.services.entwurf_anlegen` (Kategorie Information) |
| `SCHICHTBUCH_EINTRAG` | `schichtbuch.anlegen` | Kategorie (Auswahl), Titel, Text | Produktion | `schichtbuch.anlegen` | `schichtbuch.services.entwurf_anlegen` |
| `AENDERUNGSANTRAG` | `aenderungswesen.lesen`, `stammdaten.lesen` | Titel, Grund (Auswahl), Priorität (Auswahl), Beschreibung | Artikel | `aenderungswesen.anlegen` | `aenderungswesen.services.antrag_anlegen` (Status Entwurf, Referenz „KI-Vorschlag KV-…“) |

Kontext für die KI: Die Zusammenfassung erhält die Punkte der Übergabe, gefiltert auf die für den Ersteller
sichtbaren Schichtbuch-Einträge (`eintraege_sichtbar`); der Änderungsantrag erhält Erzeugnis und gültige
Stückliste. E-Mail und Schichtbuch-Eintrag erhalten nur die Stichpunkte. Die Datenkategorie wird je Anbieter nach
B1 geprüft; ist kein Anbieter freigegeben oder erreichbar, entsteht ein leerer Entwurf mit Hinweis.

## 4. Lebenszyklus

```
ENTWURF ──einreichen──▶ ZUR_FREIGABE ──freigeben──▶ AUSGEFUEHRT  (bzw. FREIGEGEBEN ohne Ausführung)
   │                         ├──ablehnen──▶ ABGELEHNT
   └──verwerfen──▶ VERWORFEN ◀──verwerfen──┘
```

- **Erzeugen** (`dienste.erzeugen`): Schalter, Rechte, Limit, Eingabelänge (`ERP_KI_AKTIONEN_MAX_EINGABE`), KI-Aufruf
  über `apps.ki.dienste` mit Zweck „KI-Entwürfe & Aktionen (Vorschlag)“; Antwort wird geparst, auf die erlaubten Felder reduziert
  (Längen, Auswahlwerte), Hinweise werden gespeichert.
- **Bearbeiten**: nur der Ersteller und nur im Status Entwurf.
- **Einreichen**: Pflichtfelder prüfen, Prüfsumme SHA-256 über Art, Titel, Eingabe und Vorschlag setzen; ab hier
  ist der Inhalt eingefroren (Trigger). Existiert eine aktive Workflow-Definition für `ki_aktionen.vorschlag`, wird
  die Freigabekette gestartet.
- **Freigeben** (`dienste.freigeben`): unter Zeilensperre Status, Prüfsumme, Schalter und `freigabe_verweigert`
  (Vier-Augen, Modulrecht, Fachrecht) erneut prüfen, dann in einer Transaktion Fachservice ausführen, Status und
  Ergebnis setzen und protokollieren. Schlägt der Fachservice fehl, wird alles zurückgerollt und der Fehlschlag
  protokolliert; der Vorschlag bleibt eingereicht. Läuft eine Freigabekette, ist die direkte Freigabe gesperrt –
  nach der letzten Genehmigung führt das Workflow-Modul den Vorschlag mit den Rechten der genehmigenden Person aus.
- **Ablehnen**: nur mit Begründung; **Verwerfen**: nur der Ersteller, bricht eine laufende Freigabekette ab.

## 5. Integrität (Trigger, Migration 0002)

- `kia_unveraenderlich` auf `ki_aktionen_kiaktionsprotokoll`: UPDATE und DELETE verboten.
- `kia_vorschlag_schutz` auf `ki_aktionen_kivorschlag`: kein DELETE; abgeschlossene Vorschläge unveränderlich;
  Nummer, Art, Ersteller, Erstellzeit, Eingabe, KI-Metadaten und Hinweise unveränderlich; nur erlaubte
  Statusübergänge; im Status *Zur Freigabe* keine Inhaltsänderung; ab Einreichung Prüfsumme Pflicht; Entscheider und
  Zeitpunkt Pflicht bei Freigabe/Ausführung/Ablehnung.
- Beide sind Pflicht-Trigger in `erp_pruefen` (danach 124). `erp_pruefen` meldet außerdem
  „Hash-Kette KI-Aktionsprotokoll: N geprüft, M Fehler“.
- Das Aktionsprotokoll ist vom allgemeinen Audit-Log ausgenommen (eigene Hash-Kette); Änderungen an Vorschlägen
  erfasst zusätzlich das allgemeine Audit-Log.

## 6. Einstellungen

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_KI_AKTIONEN_AKTIV` | `0` | Modulschalter; aus = keine neuen Vorschläge, keine Freigabe, Bestand bleibt lesbar |
| `ERP_KI_AKTIONEN_VIER_AUGEN` | `1` | Ersteller darf eigenen Vorschlag nicht freigeben |
| `ERP_KI_AKTIONEN_LIMIT_STUNDE` / `_TAG` | `20` / `100` | Vorschläge je Benutzer (über den Django-Cache gezählt) |
| `ERP_KI_AKTIONEN_MAX_EINGABE` | `8000` | Höchstlänge der Stichpunkte/eingefügten Texte in Zeichen |

Zusätzlich gelten der B1-Schalter `ERP_KI_AKTIV` und die Datenkategorie-Freigaben je Anbieter.

## 7. Rechte

| Recht | Bedeutung |
|---|---|
| lesen | Modul öffnen, eigene Vorschläge und eigenes Protokoll sehen |
| anlegen | Vorschläge erzeugen, bearbeiten, einreichen, verwerfen (zusätzlich Leserechte auf die Bezugsdaten) |
| freigeben | alle Vorschläge sehen, freigeben/ablehnen (zusätzlich Fachrecht im Zielmodul), gesamtes Protokoll, Integritätsprüfung |
| ändern, löschen | nicht verwendet |

Profile: Leitung und Fertigungsleitung *lesen, anlegen, freigeben*; Produktion, Arbeitsvorbereitung,
Qualitätsbeauftragter, Instandhaltung *lesen, anlegen*; *Nur Lesen*, Terminal, Hallenmonitor und Betriebsrat keine.

## 8. Ereignisse

`ki_aktionen.freigegeben` und `ki_aktionen.ausgefuehrt` (Webhooks/Benachrichtigungen; Daten: Vorschlag, Benutzer, beim Ausführen der Ergebnistext).

## 9. Erweitern

Eine neue Art braucht einen Eintrag in `KiVorschlag.Art` (Migration), ein Formular in `forms.py` und einen
`registrieren(Aktionsart(...))`-Aufruf mit Feldern, Rechten, Datenkategorien, Kontext-, Auswirkungs- und
Ausführungsfunktion. Die Ausführung muss einen bestehenden Fachservice nutzen, der Rechte selbst prüft und nur
Entwürfe anlegt; Zielmodule aus `AUSGESCHLOSSENE_MODULE` werden abgewiesen. Tests: Auswirkungen, keine
Schreiboperation vor Freigabe, Rechte bei Ausführung.

## 10. Tests

`apps/ki_aktionen/tests.py` (38 Tests): Schalter, Registrierung, Allowlist, Rechte, Prompt-Injection,
Antwortprüfung, Limit, Lebenszyklus, Vier-Augen, Ausführung über Schichtbuch und Änderungswesen, E-Mail ohne
Versand, Fehlschlag mit Rollback, Trigger, Hash-Kette, Workflow und Oberfläche. Der KI-Dienst ist dabei
**gemockt** (`requests.post`); echte Anbieter sind nicht getestet.

## 11. Grenzen (Stand B4)

- Vier Vorschlagsarten; weitere (z. B. Angebotstexte, Reklamationsantworten) sind nicht enthalten.
- E-Mail-Entwürfe werden nicht über das Postfach gesendet und nicht als Postfach-Entwurf gespeichert.
- Keine Schreibwerkzeuge über MCP (B3 bleibt lesend); KI-Vorschläge entstehen nur in der Oberfläche.
- Die Freigabe legt im Zielmodul nur Entwürfe an; die fachliche Freigabe dort bleibt manuell.
- Limit-Zählung über den Cache (bei lokalem Speicher-Cache je Prozess).
- Trigger nur für PostgreSQL.
