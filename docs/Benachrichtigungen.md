# Benachrichtigungszentrale (P6 / Feature D3)

Entwickleranleitung für `apps/benachrichtigungen` (Menü **Benachrichtigungen**, `/benachrichtigungen/`, Glocke in der
Kopfzeile, Dashboard-Widget). Anwenderhilfe: `hilfe/benachrichtigungen.md`, Betrieb: `deploy/INSTALLATION.md`
Abschnitt 62. Spezifikation: `docs/Feature_Agenda_P6.md`, Abschnitt D3.

## 1. Überblick

Die Zentrale **bündelt Handlungsbedarf aus den Fachmodulen je Benutzer** – Fehlteile, Freigaben, Wartungen,
Störungen, Werkzeug- und Prüfmittelfristen, Qualifikationen, Vertragsfristen und zugewiesene Schichtbuch-Einträge –
und zeigt zu jedem Hinweis die **Zuständigkeit** und, sobald der Vorgang im Fachmodul abgeschlossen ist, die
**Erledigung**.

Grundsätze:

1. **Keine Doppelführung.** Die Zentrale führt keine Fachdaten. Jede *Quelle* (`quellen.py`) liest den
   Handlungsbedarf live über die vorhandenen Services/Modelle des Fachmoduls (z. B. `workflows.services.meine_aufgaben`,
   `produktion.services.fehlteile`, `materialbereitstellung.services.fehlteiluebersicht`,
   `lager.services.unterschreitungen`, `werkzeuge.services.wartungsinfo`, `qualifikationen.services.fristen`).
   Die gespeicherte `Benachrichtigung` ist nur der persönliche Spiegel (gelesen/ausgeblendet/erledigt).
2. **Berechtigung aus dem Quellmodul.** Eine Quelle wird für einen Benutzer nur ausgewertet, wenn er im Quellmodul
   das Recht `recht` hat (`hat_recht`). Quellen ohne Modul (Freigaben, eigene Qualifikationen) sind persönlich und
   liefern nur Vorgänge des Benutzers selbst. Das Recht *Benachrichtigungen – lesen* schaltet nur die Zentrale frei,
   nicht zusätzliche Inhalte.
3. **Erledigt-Erkennung.** Meldet eine Quelle einen Vorgang nicht mehr, kennzeichnet der Abgleich die Benachrichtigung
   als erledigt (`AUTOMATISCH`, bei fehlendem Recht/abbestellter Quelle `KEIN_RECHT`). Taucht der Vorgang wieder auf,
   wird er erneut geöffnet.
4. **Wiederverwendung.** Freigaben kommen aus der Workflow-Engine (inkl. Vertretung und Eskalation, wie „Meine
   Freigaben“), der Zeitplan aus der Job-Queue (`apps/jobs`), E-Mails über das Standard-Versandpostfach
   (`apps/postfach`), Ereignisse über den Event-Bus (`apps/core/events.py`, Ereignis `benachrichtigungen.neu`),
   das Widget über die Dashboard-Registry.

Abnahmekriterien und Umsetzung:

| Kriterium | Umsetzung |
|---|---|
| Berechtigte erhalten relevante Hinweise | 12 Quellen (siehe 3.), jeweils nur mit Recht im Quellmodul; persönliche Quellen nur für den Zuständigen; Abgleich beim Öffnen (nach 5 Min.) und per Zeitplan alle 15 Min.; Glocke mit Zahl ungelesener Hinweise, Dashboard-Widget; optional E-Mail für neue dringende, zugewiesene Hinweise; Einstellungen: Quellen abbestellen, „nur mir zugewiesene“ |
| Erledigte Vorgänge und Zuständigkeiten erkennbar | Spalte *Zuständig* aus dem Fachmodul (zuständig, verantwortlich, Genehmiger/Vertretung/Gruppe/eskaliert, Ersteller) und Kennzeichen „Ihnen zugewiesen“; Status *erledigt* mit Art und Zeitpunkt (Vorgang erledigt / kein Recht mehr / ausgeblendet); Filter offen/ungelesen/erledigt/alle; Empfänger, Vorgang und erste Meldung per Trigger unveränderlich; Abgleichläufe und Aktionen im unveränderlichen Protokoll |

### Geprüfte Bestandsfunktionen

| Bestand | Ergebnis |
|---|---|
| `workflows` (Freigabe-Engine, „Meine Freigaben“, Eskalation, Vertretung) | Quelle *Freigaben* nutzt `services.meine_aufgaben(benutzer)` unverändert; Entscheidung bleibt im Workflow |
| `postfach` (Versandpostfach, Provider) | E-Mail-Zusammenfassung über `Postfach.standard_versand()` und `provider_fuer(...).senden(AusgehendeMail(...))`; kein neues Versandverfahren |
| `jobs` (Queue, Zeitpläne) | Jobtyp `benachrichtigungen.abgleich`, Standardzeitplan „Benachrichtigungen abgleichen“ (15 Min.) in `STANDARD_ZEITPLAENE` |
| `core.events` | neues Ereignis `benachrichtigungen.neu` (empfaenger, anzahl) für Webhooks/Automationen |
| `dashboard` | Widget `benachrichtigungen` |
| `instandhaltung`, `werkzeuge`, `pruefmittel`, `produktion`, `materialbereitstellung`, `lager`, `qualifikationen`, `vertraege`, `schichtbuch` | nur lesend angebunden, **keine Änderung** an diesen Modulen |
| `core.nummernkreise` | nicht verwendet – Hinweise sind keine Belege |

D3 baut auf `main` mit der gemergten Werkzeugverwaltung (D2, PR #57) auf; die Quelle *Werkzeuge* nutzt deren
`wartungsinfo`.

## 2. Datenmodell

Migrationen: `benachrichtigungen.0001_initial` (Tabellen), `benachrichtigungen.0002_trigger` (PostgreSQL-Trigger).

| Modell | Zweck | Wichtige Felder |
|---|---|---|
| `Benachrichtigung` | ein Hinweis für genau einen Empfänger | `empfaenger`, `quelle`, `kategorie`, `schluessel` (eindeutig je Empfänger, z. B. `wartung:42`), `stufe` (danger/warning/info), `titel`, `text`, `url`, `zustaendig_text`, `mir_zugewiesen`, `faellig_am`, `erstmals_am`, `aktualisiert_am`, `gelesen_am`, `erledigt_am`, `erledigung` (AUTOMATISCH/KEIN_RECHT/MANUELL) |
| `Einstellung` | persönliche Einstellungen (1:1 Benutzer) | `quellen_aus` (JSON-Liste), `nur_zugewiesen`, `mail`, `abgeglichen_am` |
| `Protokoll` | unveränderliches Protokoll | `aktion` (ABGLEICH, GELESEN, AUSGEBLENDET, WIEDER, EINSTELLUNG, MAIL), `benutzer` (ausgelöst von), `empfaenger` (NULL = Gesamtlauf), `neu`, `aktualisiert`, `erledigt`, `text` |

Indizes: `(empfaenger, erledigt_am, gelesen_am)` für Glocke und Liste, `schluessel`. Unique
`(empfaenger, schluessel)`. Benachrichtigungen werden mit dem Benutzerkonto gelöscht (CASCADE); Protokollverweise
werden dabei auf NULL gesetzt.

## 3. Quellen

| Code | Kategorie | Modul / Recht | Inhalt | Zuständig | Stufe |
|---|---|---|---|---|---|
| `freigaben` | Freigaben | – (persönlich) | offene Freigabestufen, die der Benutzer entscheiden darf (direkt, Gruppe, Freigaberecht, Vertretung, Eskalation) | „Sie“ / Benutzer / Gruppe / Freigaberecht, ggf. „eskaliert“ | dringend bei überfällig/eskaliert, sonst bald fällig |
| `fehlteile_auftraege` | Fehlteile | produktion / lesen | offene FA mit Endtermin ≤ 14 Tage oder ohne Termin, max. 100 FA je Lauf, mit Fehlmenge | Ersteller des FA | dringend ab Endtermin ≤ 2 Tage |
| `fehlteile_bereitstellung` | Fehlteile | materialbereitstellung / lesen | aktive Bereitstelllisten mit echtem Fehlbestand | Ersteller der Liste | dringend ab Bedarfstermin heute |
| `mindestbestand` | Fehlteile | lager / lesen | kritische Unterschreitungen des Mindestbestands | „Lager / Einkauf“ | bald fällig |
| `wartung` | Wartung | instandhaltung / lesen | offene Wartungsaufträge, überfällig oder fällig ≤ 7 Tage bzw. Stillstand; zugewiesene immer | `zustaendig` | dringend bei überfällig/Stillstand |
| `stoerungen` | Wartung | instandhaltung / **aendern** | Störmeldungen im Status NEU (max. 200) | „noch nicht übernommen“ | dringend bei Stillstand/hoher Priorität |
| `werkzeuge` | Wartung | werkzeuge / lesen | aktive Werkzeuge mit Frist überschritten/bald fällig oder Standmenge erreicht | „Instandhaltung (Wartungsplan)“ | dringend bei Ampel rot |
| `pruefmittel` | Wartung | pruefmittel / lesen | Kalibrierung überfällig/bald fällig, gesperrt | `verantwortlich` | bald fällig nur bei „bald“ |
| `qualifikationen` | Qualifikationen | qualifikationen / lesen | ablaufende/abgelaufene Nachweise aktiver Mitarbeitender (`services.fristen`) | „Personal / Vorgesetzte“ | dringend bei abgelaufen |
| `qualifikationen_eigen` | Qualifikationen | – (persönlich) | eigene Nachweise über `Mitarbeiter.benutzer` | „Sie“ | dringend bei abgelaufen |
| `vertraege` | Vertragsfristen | vertraege / lesen | offene Fristen mit `erinnern_ab ≤ heute` laufender Verträge | `verantwortlich` | dringend bei überfällig |
| `schichtbuch` | Schichtbuch | schichtbuch / lesen | freigegebene, nicht erledigte Einträge mit `verantwortlich = Benutzer` (max. 200) | „Sie“ | bald fällig bei offen |

Berechnungen, die für alle Benutzer gleich sind, laufen je Abgleichlauf nur einmal (`Lauf.einmal`).

## 4. Abgleich

`services.abgleichen(benutzer)` (eine Transaktion):

1. Für jede erlaubte, nicht abbestellte Quelle `ermitteln(lauf, benutzer)` aufrufen; bei „nur zugewiesene“ filtern.
2. Je Quelle höchstens `MAX_JE_QUELLE = 100` Hinweise (dringendste zuerst). Wird abgeschnitten oder wirft die
   Quelle einen Fehler, gilt die Quelle als *unsicher*: ihre offenen Benachrichtigungen werden **nicht** automatisch
   erledigt (kein falsches „erledigt“); Fehler werden geloggt und in der Meldung genannt.
3. Neue Schlüssel → `bulk_create`; bestehende → Felder aktualisieren; automatisch/aus Rechtegründen erledigte werden
   wieder geöffnet; manuell ausgeblendete nur, wenn die Stufe dringender wird (dann auch wieder ungelesen).
4. Nicht mehr gemeldete offene Benachrichtigungen → erledigt (`KEIN_RECHT`, wenn die Quelle gesperrt/abbestellt ist,
   sonst `AUTOMATISCH`).
5. `Einstellung.abgeglichen_am` setzen, Glockenzähler im Cache verwerfen, Protokoll nur bei Änderungen, Ereignis
   `benachrichtigungen.neu`, ggf. E-Mail nach dem Commit.

Auslöser: Öffnen der Zentrale (`bei_bedarf_abgleichen`, wenn älter als `ERP_BENACHRICHTIGUNG_AKTUALISIEREN_MINUTEN`),
**Jetzt abgleichen** (Recht *aendern*), Jobtyp `benachrichtigungen.abgleich` (Zeitplan ohne Benutzer → alle
Berechtigten; manuell mit *freigeben* → alle, sonst nur der Auslöser; ohne Leserecht → Fehler).
`alle_abgleichen()` schreibt einen Gesamtprotokolleintrag (`empfaenger = NULL`).

## 5. Integrität (Trigger)

| Trigger | Tabelle | Wirkung |
|---|---|---|
| `bn_protokoll_unveraenderlich` | `benachrichtigungen_protokoll` | kein UPDATE/DELETE |
| `bn_benachrichtigung_schutz` | `benachrichtigungen_benachrichtigung` | `empfaenger_id`, `schluessel`, `erstmals_am` unveränderlich |

Zusätzlich verhindert `Protokoll.save/delete` Änderungen auf Anwendungsebene. `erp_pruefen` führt beide als
Pflicht-Trigger (insgesamt **112**). Nur PostgreSQL.

## 6. Standardwerte (ohne Rückfrage gewählt)

| Wert | Standard | Ort |
|---|---|---|
| Abgleich beim Öffnen, wenn älter als | 5 Minuten (`0` = aus) | `ERP_BENACHRICHTIGUNG_AKTUALISIEREN_MINUTEN` |
| Zeitplan | alle 15 Minuten, aktiv | `apps/jobs/queue.py` `STANDARD_ZEITPLAENE` |
| E-Mail-Funktion | an (`0` = aus); je Benutzer abbestellbar, Standard aus | `ERP_BENACHRICHTIGUNG_MAIL`, `Einstellung.mail` |
| Vorlauf Fehlteile / Wartung | 14 / 7 Tage | `quellen.py` |
| Max. FA je Fehlteilprüfung / Hinweise je Quelle | 100 / 100 | `quellen.py`, `services.py` |
| Glockenzähler-Cache | 120 Sekunden, bei Änderungen verworfen | `services.ZAEHLER_SEKUNDEN` |
| E-Mail | höchstens 20 Hinweise, nur neue dringende zugewiesene | `services._mail_nach_commit` |

## 7. Rechte und Oberfläche

Rechte-Modul **Benachrichtigungen** (`benachrichtigungen`): *lesen* = Zentrale, Glocke, Widget, Einstellungen
ansehen, eigenes Protokoll; *aendern* = gelesen markieren, ausblenden/einblenden, Einstellungen ändern, eigener
Sofortabgleich; *freigeben* = „Alle abgleichen“ (Job), Gesamtläufe im Protokoll; *anlegen*/*loeschen* nicht
verwendet. Profile siehe `apps/core/profile.py` (Kommentarblock D3) und INSTALLATION Abschnitt 62.

| URL | View | Recht |
|---|---|---|
| `/benachrichtigungen/` | `index` (Filter Status/Kategorie/zugewiesen, Kennzahlen) | lesen |
| `/benachrichtigungen/anzahl/` | `anzahl` (JSON für die Glocke) | lesen |
| `/benachrichtigungen/<pk>/oeffnen/` | `oeffnen` (gelesen markieren, Weiterleitung nur auf lokale Pfade) | lesen |
| `/benachrichtigungen/gelesen/`, `…/<pk>/ausblenden/`, `…/<pk>/einblenden/`, `…/abgleichen/` | POST | aendern |
| `/benachrichtigungen/abgleich-alle/` | POST, Job einreihen (eindeutig) | freigeben |
| `/benachrichtigungen/einstellungen/` | GET lesen, POST aendern | lesen / aendern |
| `/benachrichtigungen/protokoll/` | eigenes, `?alle=1` Gesamtläufe | lesen / freigeben |

Die Glocke in `templates/base.html` erscheint nur mit Leserecht und lädt den Zähler per `fetch` nach – sie kostet
die Seitenauslieferung keine Datenbankabfrage. Alle Listen bleiben im Query-Budget (`tests_performance`).

Datenschutz: Lesezeitpunkte werden nicht ausgewertet oder anderen angezeigt; das Markieren als gelesen wird nicht
protokolliert; Gesamtläufe zeigen nur Summen. Personenbezogene Qualifikationshinweise nur mit Recht
*Qualifikationen*. Hinweise gehen nur an den jeweiligen Empfänger, es gibt keine Auswertung je Person.

## 8. Erweitern

Neue Quelle in `quellen.py`:

```python
@quelle("code", "Titel", "kategorie", modul="modulcode", recht="lesen", beschreibung="…")
def meine_quelle(lauf, benutzer):
    return [Hinweis(schluessel=f"code:{obj.pk}", titel="…", url=_url("app:detail", obj.pk), stufe="warning",
                    zustaendig_id=obj.zustaendig_id, zustaendig_text="…", faellig_am=obj.faellig_am)]
```

Regeln: Schlüssel stabil und eindeutig je Vorgang; für alle Benutzer gleiche Daten über `lauf.einmal(...)`;
Quellen dürfen nur lesen; neue Kategorie in `KATEGORIEN` ergänzen; Test mit echten Daten in
`apps/benachrichtigungen/tests.py` ergänzen.

## 9. Grenzen

- Kein Echtzeit-Push (WebSocket/Browser-Push): Hinweise erscheinen beim Öffnen (nach 5 Min.) bzw. spätestens mit
  dem Zeitplanlauf (15 Min.); die Glocke aktualisiert beim Seitenaufruf.
- Keine frei formulierten Nachrichten zwischen Benutzern und keine Gruppenzustellung – Empfänger ergeben sich
  ausschließlich aus Rechten und Zuständigkeiten der Quellmodule.
- Höchstens 100 Hinweise je Quelle und Benutzer, Fehlteilprüfung für höchstens 100 Fertigungsaufträge je Lauf.
- Zuständigkeit bei Fehlteilen ist der Ersteller des Auftrags bzw. der Liste (es gibt kein Feld „Disponent“).
- Störmeldungen verlinken auf die Störmeldungsliste (keine Detailseite).
- E-Mail nur über ein eingerichtetes Standard-Versandpostfach; Links nur absolut, wenn `ERP_BASIS_URL` gesetzt ist.
- Trigger nur für PostgreSQL.
