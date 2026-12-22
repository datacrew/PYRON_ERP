# Audit- und Datenqualitäts-Cockpit (P6 / Feature D4)

Entwickleranleitung für `apps/datenqualitaet` (Menü **Datenqualität**, `/datenqualitaet/`). Anwenderhilfe:
`hilfe/datenqualitaet.md`, Betrieb: `deploy/INSTALLATION.md` Abschnitt 63. Spezifikation:
`docs/Feature_Agenda_P6.md`, Abschnitt D4.

## 1. Überblick

Das Cockpit **zeigt fehlende oder widersprüchliche Stammdaten und Einstellungen** und **bündelt die Ergebnisse der
bestehenden Prüfkommandos** (`erp_pruefen`: GoBD-Trigger, Hash-Ketten, Prüfsummen). Jeder Hinweis ist ein *Befund*
mit **Ursache** und **Verweis auf die betroffene Stelle**; **Zuständigkeit** und **Bearbeitungsstatus** werden im
Cockpit geführt.

Grundsätze:

1. **Nur lesen.** Prüfregeln (`regeln.py`) lesen die Fachmodule über ihre Modelle bzw. die vorhandenen
   Prüffunktionen. Das Cockpit korrigiert nichts; GoBD-geschützte Daten, Trigger und Hash-Ketten bleiben unberührt.
2. **Abgleich statt Doppelführung.** Ein Prüflauf gleicht die Treffer aller Regeln mit den gespeicherten Befunden ab:
   neu → *offen*, nicht mehr gemeldet → automatisch *behoben*, erneut gemeldet → *wieder offen*. Titel, Ursache,
   Verweis und Stufe werden bei jedem Lauf aus der Regel fortgeschrieben.
3. **Berechtigung aus dem Quellmodul.** Jede Regel nennt ein `quellmodul`; Befunde sieht nur, wer dort *lesen* darf.
   Integritätsbefunde zusätzlich nur mit *Verwaltung – lesen* oder *Datenqualität – freigeben*.
4. **Fehlerisolation.** Schlägt eine Regel fehl, bleiben ihre Befunde unverändert (keine falschen „behoben“); der
   Fehler steht im Prüflauf.
5. **Wiederverwendung.** Integritätsregeln rufen die bestehenden Funktionen auf (`fibu.services.kette_pruefen`,
   `zeiterfassung.services.kette_pruefen`, `core.sicherheit.kette_pruefen`, `*.services.integritaet_pruefen`) und die
   Trigger-Liste `PFLICHT_TRIGGER` aus `erp_pruefen`; Zeitplan über die Job-Queue, Ereignis über den Event-Bus.

Abnahmekriterium und Umsetzung:

| Kriterium | Umsetzung |
|---|---|
| Jeder Hinweis enthält Ursache und Verweis auf die betroffene Stelle | `Befund.ursache` (Pflicht, je Treffer formuliert: Mangel, Folge, Abhilfe) und `Befund.url` + `objekt_text` (Link auf Artikel, Partner, Arbeitsplatz, Firmendaten, Nummernkreise, Postfächer, Jobs, Ketten-/Protokollseiten; bei Triggern Tabelle und Triggername). Test `AbnahmeTests` prüft für alle Regeln mit echten Daten, dass Ursache und Verweis gesetzt sind und der Verweis auflösbar ist. |

### Geprüfte Bestandsfunktionen

| Bestand | Ergebnis |
|---|---|
| `erp_pruefen` | `PFLICHT_TRIGGER` wird gelesen; Ketten-/Integritätsfunktionen werden aufgerufen; die PDF-freie Belegprüfung ist wie bei `--ohne-pdf` nachgebildet (`regeln._belege_kette_ohne_pdf`). Das Kommando selbst bleibt unverändert (nur drei neue Pflicht-Trigger, gesamt **115**). |
| `stammdaten`, `core` (Mandant, Nummernkreis), `postfach`, `jobs` | nur lesend angebunden, **keine Änderung** |
| `erp_grunddaten.NUMMERNKREISE` | Referenzliste für „Nummernkreis fehlt“ |
| `jobs` | Jobtyp `datenqualitaet.pruefung`, Zeitplan „Datenqualität prüfen“ (täglich) in `STANDARD_ZEITPLAENE` |
| `core.events` | neues Ereignis `datenqualitaet.pruefung_abgeschlossen` (lauf, neu, offen) |
| `core.nummernkreise` | nicht verwendet – Befunde sind keine Belege |

D4 baut auf `main` mit D1–D3 auf; es gibt keine fachliche Abhängigkeit zu D2/D3.

## 2. Datenmodell

Migrationen: `datenqualitaet.0001_initial` (Tabellen), `datenqualitaet.0002_trigger` (PostgreSQL-Trigger).

| Modell | Zweck | Wichtige Felder |
|---|---|---|
| `Befund` | ein Mangel an genau einer Stelle | `regel`, `schluessel` (unique, `<regel>:<id>`), `bereich`, `quellmodul`, `stufe`, `titel`, `ursache`, `url`, `objekt_text`, `status` (OFFEN/IN_BEARBEITUNG/AKZEPTIERT/BEHOBEN), `zustaendig` (FK User, SET_NULL), `notiz`, `erstmals_am`, `zuletzt_am`, `behoben_am`, `geaendert_am` |
| `Lauf` | Prüflauf (unveränderlich) | `zeitpunkt`, `benutzer` (NULL = Zeitplan), `regeln`, `neu`, `wieder`, `behoben`, `offen`, `fehler` (JSON), `dauer_ms` |
| `Protokoll` | Verlauf je Befund (unveränderlich) | `befund` (PROTECT), `aktion` (NEU/WIEDER/BEHOBEN/STATUS/ZUWEISUNG/NOTIZ), `benutzer`, `vorher`, `nachher`, `text` |

Indizes: `dq_befund_status` (status, bereich), `dq_befund_zustaendig`, `dq_befund_regel`, `dq_prot_zeit`.

## 3. Prüfregeln

| Code | Bereich | Quellmodul | Stufe | Prüfung |
|---|---|---|---|---|
| `artikel_ohne_ek` | Stammdaten | stammdaten | Warnung | aktive Rohstoffe/Handelswaren/Betriebsmittel mit EK 0 |
| `artikel_ohne_vk` | Stammdaten | stammdaten | Warnung | aktive Fertigartikel/Handelswaren mit VK 0 |
| `erzeugnis_ohne_stueckliste` | Stammdaten | stammdaten | Warnung | Fertigartikel/Halbzeug ohne aktive, verwendbare Stückliste |
| `erzeugnis_ohne_arbeitsplan` | Stammdaten | stammdaten | Hinweis | Fertigartikel/Halbzeug ohne aktiven, verwendbaren Arbeitsplan |
| `artikel_ean_doppelt` | Stammdaten | stammdaten | Kritisch | gleiche EAN an mehreren Artikeln (ein Befund je Artikel) |
| `artikel_gewicht_widerspruch` | Stammdaten | stammdaten | Warnung | Netto- > Bruttogewicht |
| `artikel_ursprung_ohne_zolltarif` | Stammdaten | stammdaten | Hinweis | Ursprungsland außerhalb der EU ohne Zolltarifnummer |
| `partner_ohne_adresse` | Stammdaten | stammdaten | Kritisch | aktiver Partner ohne Adresse |
| `kunde_ohne_zahlungsbedingung` | Stammdaten | stammdaten | Hinweis | aktiver Kunde ohne Zahlungsbedingung |
| `lieferant_ohne_iban` | Stammdaten | stammdaten | Hinweis | aktiver Lieferant ohne IBAN |
| `kunde_eu_ohne_ustid` | Stammdaten | stammdaten | Warnung | Haupt-/Rechnungsadresse in anderem EU-Staat, keine USt-IdNr. |
| `partner_name_doppelt` | Stammdaten | stammdaten | Hinweis | gleicher Name (Groß-/Kleinschreibung egal) bei mehreren aktiven Partnern |
| `arbeitsplatz_ohne_kostensatz` | Stammdaten | stammdaten | Hinweis | aktiver Arbeitsplatz mit Platzkostensatz 0 |
| `mandant_unvollstaendig` | Einstellungen | verwaltung | Kritisch | Firmendaten fehlen bzw. Anschrift, USt-IdNr./Steuernummer, IBAN |
| `nummernkreis_fehlt` | Einstellungen | verwaltung | Kritisch | Kreis aus `erp_grunddaten.NUMMERNKREISE` fehlt |
| `kein_versandpostfach` | Einstellungen | postfach | Warnung | `Postfach.standard_versand()` ist leer |
| `worker_inaktiv` | Einstellungen | jobs | Kritisch | aktive Zeitpläne, aber kein Worker mit Lebenszeichen < `ERP_DQ_WORKER_MINUTEN` |
| `gobd_trigger` | Integrität | verwaltung | Kritisch | Pflicht-Trigger aus `erp_pruefen` fehlt oder ist deaktiviert |
| `kette_belege` | Integrität | verwaltung | Kritisch | Belegkette ohne PDFs |
| `kette_fibu`, `kette_zeiterfassung`, `kette_sicherheit` | Integrität | fibu / zeiterfassung / verwaltung | Kritisch | Hash-Ketten |
| `pruefsummen_schichtbuch`, `_personal`, `_qualifikationen`, `_schichtplanung`, `_lohnvorbereitung` (ohne Dateien), `_materialbereitstellung` | Integrität | jeweiliges Modul | Kritisch | Prüfsummen/Hash-Ketten der Module |

Integritätsbefunde werden je Fehlertext gebildet (Schlüssel = SHA-256-Präfix des Texts). Die Regeln mit
`integritaet=True` (Hash-Ketten) lassen sich über `ERP_DQ_INTEGRITAET=0` abschalten; ihre Befunde bleiben dann
unverändert stehen. Die Trigger-Regel läuft immer.

## 4. Prüflauf und Bearbeitung

`services.pruefen(benutzer=None, codes=None, fortschritt=None)` → `Lauf`:

1. aktive Regeln ausführen (Ausnahme je Regel abfangen und im Lauf vermerken),
2. in einer Transaktion mit `select_for_update` abgleichen (`bulk_create`/`bulk_update`, Protokoll gesammelt),
3. bei Vollläufen Befunde entfallener Regeln schließen,
4. `Lauf` schreiben, Ereignis `datenqualitaet.pruefung_abgeschlossen` senden.

`codes=[…]` prüft gezielt einzelne Regeln („Erneut prüfen“ im Befund); dann werden nur deren Befunde abgeglichen.

Bearbeitung (`status_setzen`, `zuweisen`, `uebernehmen`, `notiz_setzen`) sperrt den Befund und schreibt je
Änderung einen Protokolleintrag. Regeln:

- *Behoben* ist nicht manuell setzbar (`DQFehler`), nur durch den Prüflauf.
- *Akzeptiert* verlangt eine Begründung und in der Oberfläche das Recht *freigeben*; akzeptierte Befunde bleiben bei
  weiteren Meldungen akzeptiert und werden behoben, sobald die Regel sie nicht mehr meldet.
- Zuständig kann nur werden, wer den Befund sehen darf und *Datenqualität – ändern* hat
  (`services.darf_bearbeiten`).

Job `datenqualitaet.pruefung` (Sperre `datenqualitaet_pruefung`, ein Versuch): ohne Benutzer nur über Zeitplan,
manuell nur mit *aendern*. „Jetzt prüfen“ reiht den Job ein, wenn `jobs.queue.worker_status()` einen aktiven Worker
meldet, sonst läuft die Prüfung im Request.

## 5. Integrität (Trigger)

| Trigger | Tabelle | Wirkung |
|---|---|---|
| `dq_protokoll_unveraenderlich` | `datenqualitaet_protokoll` | kein UPDATE/DELETE |
| `dq_lauf_unveraenderlich` | `datenqualitaet_lauf` | kein UPDATE/DELETE |
| `dq_befund_schutz` | `datenqualitaet_befund` | `regel`, `schluessel`, `erstmals_am` unveränderlich; kein DELETE |

Zusätzlich verhindern `Lauf.save/delete` und `Protokoll.save/delete` Änderungen auf Anwendungsebene. `erp_pruefen`
führt die drei Trigger als Pflicht-Trigger (insgesamt **115**). Nur PostgreSQL. Befunde, Läufe und Protokoll sind
vom allgemeinen Audit-Log ausgenommen (`core/signals.py`), weil sie ein eigenes unveränderliches Protokoll haben.

## 6. Standardwerte (ohne Rückfrage gewählt)

| Wert | Standard | Ort |
|---|---|---|
| Zeitplan | täglich (1440 Min.), aktiv | `apps/jobs/queue.py` `STANDARD_ZEITPLAENE` |
| Hash-Ketten im Prüflauf | an (`0` = aus) | `ERP_DQ_INTEGRITAET` |
| Worker-Lebenszeichen gilt als veraltet nach | 10 Minuten | `ERP_DQ_WORKER_MINUTEN` |
| Artikelarten mit EK-Pflicht / VK-Pflicht | Rohstoff, Handelsware, Betriebsmittel / Fertigartikel, Handelsware | `regeln.py` |
| Integritätsbefunde sichtbar | Verwaltung lesen oder Datenqualität freigeben | `services.darf_integritaet` |

## 7. Rechte und Oberfläche

Rechte-Modul **Datenqualität** (`datenqualitaet`): *lesen* = Cockpit, Befund, Regeln, Läufe, Protokoll; *aendern* =
übernehmen, zuweisen, Status (offen/in Bearbeitung), Notiz, Prüfung starten, Regel erneut prüfen; *freigeben* =
Ausnahme akzeptieren, Integritätsbefunde sehen; *anlegen*/*loeschen* nicht verwendet.

Profile (`apps/core/profile.py`, Kommentarblock D4): Administrator alle; Leitung L/AE/F; Sachbearbeiter Einkauf,
Vertrieb, Fertigungsleitung, Qualitätsbeauftragter, Arbeitsvorbereitung, Lagerist, Buchhaltung, Personalverwaltung
L/AE; „Nur Lesen“ L (über „*-verwaltung“); Produktion, Instandhaltung, Terminal, Hallenmonitor, Betriebsrat und die
übrigen Spezialprofile kein Recht (gezielt vergebbar).

| URL | View | Recht |
|---|---|---|
| `/datenqualitaet/` | `index` (Kennzahlen, Bereiche, Filter Status/Stufe/Regel/Zuständig/Suche) | lesen |
| `/datenqualitaet/<pk>/` | `befund` (Ursache, Verweis, Verlauf, Bearbeitung) | lesen, Befund sichtbar |
| `/datenqualitaet/<pk>/aktion/` | POST `uebernehmen`, `status`, `zuweisen`, `notiz`, `erneut` | aendern (`AKZEPTIERT`: freigeben) |
| `/datenqualitaet/pruefen/` | POST, Job oder sofort | aendern |
| `/datenqualitaet/regeln/` | sichtbare Regeln mit offenen Befunden | lesen |
| `/datenqualitaet/laeufe/` | Prüfläufe (Summen) | lesen |
| `/datenqualitaet/protokoll/` | Verlauf sichtbarer Befunde | lesen |

Nicht sichtbare Befunde liefern 404. Alle Listen bleiben im Query-Budget (`tests_performance`); Verweise sind lokale
Pfade aus `reverse()`.

## 8. Erweitern

```python
from apps.datenqualitaet.regeln import Treffer, link, regel
from apps.datenqualitaet.models import Bereich, Stufe

@regel("mein_code", "Titel", Bereich.STAMMDATEN, "stammdaten", stufe=Stufe.WARNUNG, beschreibung="…")
def mein_code():
    for obj in Modell.objects.filter(...):
        yield Treffer(str(obj.pk), "Ursache: Mangel – Folge – Abhilfe.", link("app:detail", obj.pk), f"Objekt {obj}")
```

Regeln: nur lesen; Schlüssel stabil je betroffener Stelle; Ursache und Verweis immer setzen (Abnahmetest);
`quellmodul` = Rechte-Modul der Stelle; Regel in `hilfe/datenqualitaet.md` und hier in Abschnitt 3 ergänzen.

## 9. Grenzen

- Keine automatische Korrektur – das Cockpit verweist nur auf die Stelle.
- Archiv-PDFs der Belege, DMS-Dateien (SHA-256) und Lohn-Exportdateien werden nicht gelesen; dafür bleibt
  `erp_pruefen` ohne `--ohne-pdf` bzw. `dms_worm_pruefen` zuständig. ArbZG-Prüfung bleibt in der Zeiterfassung.
- Stücklisten-/Arbeitsplanprüfung berücksichtigt keine zukünftigen „gültig ab“-Daten und keine Chargenbedingungen
  (es genügt eine aktive, verwendbare Revision).
- Dublettenprüfung nur über exakt gleichen Namen (ohne Unschärfe), USt-IdNr. nur auf Vorhandensein (keine
  Bestätigungsabfrage).
- Keine E-Mail-Benachrichtigung über neue Befunde (Anbindung über das Ereignis möglich); Integritätsbefunde stehen nur
  im Cockpit und in `erp_pruefen`.
- Trigger nur für PostgreSQL; die Trigger-Regel liefert auf anderen Datenbanken keine Befunde.
