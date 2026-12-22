# Werkzeug- und Vorrichtungsverwaltung (P6 / Feature D2)

Entwickleranleitung für `apps/werkzeuge` (Menü **Werkzeugverwaltung**, `/werkzeuge/`).
Anwenderhilfe: `hilfe/werkzeuge.md`, Betrieb: `deploy/INSTALLATION.md` Abschnitt 61. Spezifikation:
`docs/Feature_Agenda_P6.md`, Abschnitt D2.

## 1. Überblick

Das Modul verwaltet **einzeln identifizierbare Werkzeuge, Vorrichtungen und Formen** (Betriebsmittel mit eigener
Nummer, z. B. Stanz- und Biegewerkzeuge, Spritzgussformen, Spann- und Prüfvorrichtungen):

1. **Bestand** – Werkzeugliste mit Kennzahlen (Bestand, im Lager, im Einsatz, extern, gesperrt, defekt), Filter nach
   Art, Einsatzort, Zustand und Status, Scan-Suche (exakte Nummer öffnet das Werkzeug direkt).
2. **Einsatzort** – Stammplatz (Lagerort/-platz) und aktueller Ort: *im Lager*, *am Arbeitsplatz* oder *extern*
   (Härterei, Reparatur, Kunde). Änderungen nur über Aktionen: **Ausgabe**, **Umsetzung**, **Übergabe extern**,
   **Rückgabe**.
3. **Zustand und Status** – Zustand *Gut / Verschleiß / Defekt / In Reparatur*, Status *Aktiv / Gesperrt /
   Ausgemustert* (Sperre mit Grund, Ausmusterung endgültig).
4. **Verfügbarkeit** – Übersicht für einen Zeitraum (Standard 14 Tage) mit Reservierungen, Ampel aus der
   Instandhaltung und „frei/belegt".
5. **Reservierung für Aufträge** – Reservierung je Fertigungsauftrag (optional Arbeitsgang, Arbeitsplatz) oder mit
   Zweck; keine Überschneidung aktiver Reservierungen (Geschäftslogik **und** Trigger). Der Fertigungsauftrag zeigt
   seine reservierten Werkzeuge und startet die Reservierung über die Verfügbarkeit.
6. **Prüffristen und Standzeit** – werden aus der **Instandhaltung gelesen** (Wartungspläne, Zähler, offene
   Wartungsaufträge und Störmeldungen mit Objekt „Werkzeug"); überschrittene Frist oder erreichte Standmenge sperrt
   die Ausgabe.
7. **Werkzeugprotokoll** – unveränderlich, mit Einsatzort und Zustand vorher/nachher, Reservierung, Nutzung und
   Benutzer.

Abnahmekriterien und Umsetzung:

| Kriterium | Umsetzung |
|---|---|
| Verfügbarkeit und Zuordnung nachvollziehbar | aktueller Ort mit Arbeitsplatz/externem Ort, Zeitpunkt und zugehöriger Reservierung am Werkzeug; Verfügbarkeitsübersicht je Zeitraum; jede Ortsänderung, Zustandsänderung, Reservierung, Sperre und Nutzung im Werkzeugprotokoll mit vorher/nachher (Trigger: nur fortschreibbar); Werkzeuge und Reservierungen sind nicht löschbar, abgeschlossene Reservierungen unveränderlich |
| Bestehende Wartungsdaten bleiben maßgeblich | **keine eigenen Prüffristen, Intervalle oder Zählerstände** im Modul; Werkzeug ist ein zusätzliches Objekt der Instandhaltung (wie Arbeitsplatz und Anlage); Fristen, Ampel und Standzeit werden zur Laufzeit aus `instandhaltung` berechnet (`instandhaltung.services.faelligkeit`); Nutzung bei der Rückgabe wird als Zählerstand der Instandhaltung gebucht (Quelle „Werkzeugrückgabe"); Störungen werden als Störmeldung der Instandhaltung angelegt |

### Abgrenzung (Agenda: „vorab klären")

| Bereich | Zuständig | Begründung |
|---|---|---|
| Prüffristen, Wartung, Überholung, Standzeitzähler von Werkzeugen | **Instandhaltung** (`apps/instandhaltung`, Objekt „Werkzeug") | dort existieren Intervalle (Zeit/Zähler), Fälligkeitsjob, Wartungsaufträge, Ersatzteilentnahme und Nachweis mit SHA-256 – eine zweite Fristenlogik würde auseinanderlaufen |
| Messende Prüfmittel, Lehren mit Kalibrierpflicht | **Prüfmittel** (`apps/pruefmittel`) | Kalibrierung mit Messwerten, Toleranzen und Kalibrierschein ist eine eigene Fachlogik; Prüfmittel werden hier nicht geführt |
| Verbrauchswerkzeuge mit Mengenbestand (Wendeplatten, Bohrer, Fräser) | **Lager** (Artikel der Art „Werkzeug") | Mengenbestand, Lagerjournal und Bestellvorschläge bleiben im Lager; ein Werkzeug kann auf einen solchen Artikel als *Werkzeugtyp* verweisen, bucht aber **keine** Lagerbewegungen |
| Aktivierte Werkzeuge im Anlagevermögen | **Anlagen** (`apps/anlagen`) | optionaler Verweis `anlage` (Inventarnummer); AfA bleibt in der Anlagenbuchhaltung |

**Geprüfte Bestandsfunktionen**

| Bestand | Ergebnis |
|---|---|
| `instandhaltung` (P5 E3: Zähler, Wartungsplan, Wartungsauftrag, Störmeldung mit Objekt Arbeitsplatz/Anlage) | um Objekt **Werkzeug** erweitert (Migration `instandhaltung.0004_werkzeug_als_objekt`, Constraint „mindestens ein Objekt"); Formulare, Suche, REST-API (Feld und Filter `werkzeug`) erweitert; neue Zählerstand-Quelle `WERKZEUG` |
| `pruefmittel` (E6) | bleibt unverändert; Abgrenzung siehe oben |
| `stammdaten.Artikel` (Art `WERKZEUG`) | optionaler Verweis als Werkzeugtyp; Artikel ohne Werkzeug-Art als „für Erzeugnis" |
| `stammdaten.Arbeitsplatz`, `produktion.Fertigungsauftrag`/`FAArbeitsgang` | Einsatzort und Reservierungsbezug; Arbeitsplatz der Reservierung = Arbeitsplatz des Arbeitsgangs, falls leer |
| `lager.Lagerort`/`Lagerplatz` | Stammplatz (nur Anzeige, keine Bestandsbuchung) |
| `core.nummernkreise` | neuer Kreis `WERKZEUG` |

## 2. Datenmodell

Migrationen: `werkzeuge.0001_initial` (Tabellen), `werkzeuge.0002_trigger` (PostgreSQL-Trigger),
`werkzeuge.0003_grunddaten` (Nummernkreis `WERKZEUG`) sowie `instandhaltung.0004_werkzeug_als_objekt`.

| Modell / Tabelle | Inhalt |
|---|---|
| `Werkzeug` / `werkzeuge_werkzeug` | `nummer` (eindeutig, fest), `bezeichnung`, `art` (WERKZEUG/VORRICHTUNG/FORM/SONSTIG), `artikel` (Werkzeugtyp), `erzeugnis`, `hersteller`, `typ`, `seriennummer`, `zeichnung`, `eigentuemer` (Kundenwerkzeug), `anlage`, Stammplatz `lagerort`/`lagerplatz`, `standmenge`, `zustand`, `status`, `sperrgrund`, Einsatzort `ort` (LAGER/ARBEITSPLATZ/EXTERN), `ort_arbeitsplatz`, `ort_extern`, `ort_seit`, `ort_reservierung`, `bemerkung`, Zeitstempel |
| `Reservierung` / `werkzeuge_reservierung` | `werkzeug`, `auftrag`, `arbeitsgang`, `arbeitsplatz`, `von`, `bis` (Tage, inklusiv), `zweck`, `status` (RESERVIERT/AUSGEGEBEN/ERLEDIGT/STORNIERT), `ausgegeben_am`, `erledigt_am`, `stornogrund`, `erstellt_von/_am` |
| `Werkzeugprotokoll` / `werkzeuge_werkzeugprotokoll` | `werkzeug`, `reservierung`, `aktion` (ANGELEGT, GEAENDERT, RESERVIERT, RES_GEAEND, RES_STORNO, AUSGABE, UMSETZUNG, EXTERN, RUECKGABE, ZUSTAND, GESPERRT, ENTSPERRT, AUSGEMUSTERT, NUTZUNG, STOERUNG), `ort_vorher/_nachher`, `zustand_vorher/_nachher`, `menge` (Nutzung), `text`, `benutzer`, `zeitpunkt` |
| Instandhaltung: `Zaehler`, `Wartungsplan`, `Wartungsauftrag`, `Stoermeldung` | neues Feld `werkzeug` (FK, PROTECT, `related_name="ih_<modell>"`) |

Fachregeln (`services.py`, alle Änderungen mit Zeilensperre `SELECT … FOR UPDATE OF` auf dem Werkzeug):

- **Reservieren** (`reservieren`): Status *Aktiv* nötig; ohne Auftrag ist ein Zweck Pflicht; Arbeitsgang nur mit
  Auftrag; keine Überschneidung mit aktiven Reservierungen (RESERVIERT/AUSGEGEBEN). Zustand und Prüffrist blockieren
  die Reservierung **nicht** (Rückgabewert `hinweise`), wohl aber die Ausgabe.
- **Ausgeben** (`ausgeben`): nur aus dem Lager; gesperrt bei Status ≠ Aktiv, Zustand *Defekt/In Reparatur*,
  überschrittener Prüffrist oder erreichter Standmenge. Mit Reservierung → diese wird *ausgegeben* (Beginn ggf. auf
  heute vorgezogen, wenn dazwischen frei); ohne Reservierung darf heute keine andere Reservierung bestehen.
- **Umsetzen**: nur zwischen Arbeitsplätzen. **Extern übergeben**: nur aus dem Lager (optional neuer Zustand).
- **Zurückgeben**: vom Arbeitsplatz oder von extern ins Lager; ausgegebene Reservierung → *erledigt*; optional
  Zustand, **Nutzung** (auf den ersten aktiven Zähler des Werkzeugs in der Instandhaltung; ohne Zähler Fehler und
  keine Teilbuchung) und Störmeldung.
- **Sperren/Entsperren/Ausmustern**: Sperre mit Grund; Ausmustern nur im Lager ohne aktive Reservierung, endgültig.
  Wartungspläne werden beim Ausmustern **nicht** automatisch deaktiviert (Entscheidung der Instandhaltung).
- `wartungsinfo(werkzeuge)` liest Fristen/Zähler/offene Vorgänge für beliebig viele Werkzeuge in **4 Abfragen**;
  `verfuegbarkeit(werkzeuge, von, bis)` ergänzt eine Abfrage für Reservierungen.

## 3. Integrität (Trigger)

Trigger (Migration 0002, nur PostgreSQL; `erp_pruefen` prüft sie als Pflicht-Trigger, gesamt **110**):

| Trigger | Regel |
|---|---|
| `wz_werkzeug_schutz` | Werkzeuge nicht löschbar; Nummer unveränderlich; ausgemusterte Werkzeuge unveränderlich |
| `wz_reservierung_schutz` | Reservierungen nicht löschbar; Werkzeug/Erstellung fest; erledigte und stornierte Reservierungen unveränderlich; **keine Überschneidung** aktiver Reservierungen desselben Werkzeugs (auch bei direktem SQL) |
| `wz_protokoll_unveraenderlich` | Werkzeugprotokoll nur fortschreibbar |

Das Werkzeugprotokoll ist in `apps/core/signals.py` vom generischen Änderungsprotokoll ausgeschlossen (eigenes
Protokoll); Werkzeug und Reservierung laufen weiterhin über das Audit-Log. Lagerjournal und GoBD-Hashketten werden
nicht berührt (keine Lager- oder Finanzbuchungen). Die Nummernvergabe läuft ausschließlich über
`apps/core/nummernkreise.py` (`naechste_nummer("WERKZEUG")`).

## 4. Standardwerte (ohne Rückfrage gewählt)

| Thema | Standard |
|---|---|
| Nummernkreis | `WERKZEUG`, Präfix `WZ-`, 5 Stellen, fortlaufend, **nicht** jahresbezogen (Werkzeuge leben viele Jahre); eigene Nummer bei der Anlage möglich (z. B. Kundenwerkzeugnummer) |
| Hinweis „Frist bald fällig" | 14 Tage vor dem Fälligkeitsdatum bzw. im Zählervorlauf des Wartungsplans (`services.FRIST_HINWEIS_TAGE`) |
| Ampel | rot = Frist überschritten oder Standmenge erreicht (Ausgabe gesperrt); gelb = Frist bald, offene Wartungsaufträge oder Störmeldungen; grün sonst |
| Verfügbarkeitszeitraum | heute + 13 Tage (14 Tage), höchstens 92 Tage |
| Reservierung trotz Frist/Zustand | erlaubt mit Hinweis – die Ausgabe bleibt gesperrt, bis die Instandhaltung die Wartung erledigt hat |
| Nutzung bei Rückgabe | Buchung auf den ersten aktiven Zähler des Werkzeugs (niedrigste ID) |
| Standmenge | optionales Feld am Werkzeug; Prozent = Zählerstand ÷ Standmenge |
| Listen | 50 Einträge je Seite; Werkzeugdetail zeigt die letzten 50 Protokolleinträge |
| Ausgemusterte Werkzeuge | in der Liste ausgeblendet (Filter „Status → Alle") |

## 5. Rechte und Oberfläche

Rechte-Modul `werkzeuge` (Modulabgleich bei `migrate`):

| Aktion | erlaubt |
|---|---|
| lesen | Werkzeugliste, Verfügbarkeit, Reservierungen, Details mit Prüffristen und Standzeit, Protokoll; **Störung melden** |
| anlegen | Werkzeuge anlegen, Werkzeuge reservieren |
| aendern | Stammdaten ändern, Ausgabe, Umsetzung, Übergabe extern, Rückgabe, Zustand, Reservierungen ändern/stornieren |
| freigeben | Werkzeuge sperren, entsperren, ausmustern |
| loeschen | nicht verwendet – nichts wird gelöscht |

Profile (`apps/core/profile.py`): Fertigungsleitung und Instandhaltung lesen/anlegen/ändern/freigeben; Produktion und
Lagerist lesen/anlegen/ändern; Arbeitsvorbereitung lesen/anlegen; Qualitätsbeauftragter lesen; Leitung
lesen/freigeben; *Nur Lesen* lesen (über `*-verwaltung`); Terminal, Hallenmonitor, Betriebsrat keine.
Links in Instandhaltung (Wartungsplan, Zähler) und Fertigungsauftrag erscheinen nur bei Leserecht im Zielmodul.
Wartungspläne und Zähler werden in der Instandhaltung gepflegt (`/instandhaltung/plaene/neu/?werkzeug=<id>`
belegt das Objekt vor).

Seiten (`urls.py`): `/werkzeuge/` (Liste, `?scan=1&q=<nummer>`), `verfuegbarkeit/` (`?von&bis&auftrag`),
`reservierungen/`, `reservierungen/<id>/` (ändern/stornieren), `protokoll/`, `neu/`, `<id>/`, `<id>/bearbeiten/`,
`<id>/reservieren/` (`?auftrag=<nummer>`), `<id>/aktion/<name>/` (POST; `ausgeben`, `umsetzen`, `extern`,
`zurueckgeben`, `zustand`, `stoerung`, `sperren`, `entsperren`, `ausmustern`). Alle Listen haben eine feste
Abfragezahl (≤ 15, Test `test_abfragebudget` und `apps/core/tests_performance.py`); mobil geprüft über
`tests_ui/mobil_check.py` (Tabellen als Karten, Touch-Ziele über `erp-mobil.css`).

## 6. Erweitern

- Neue Aktion: Service-Funktion mit `_sperren()` und `protokollieren()`, Eintrag in `views.AKTIONEN`
  (Formular, Recht, Ausführung, Meldung) und Karte in `templates/werkzeuge/detail.html`; ggf. neue
  `Werkzeugprotokoll.Aktion` (Migration nur für `choices`).
- Neue Fristquelle: nur über die Instandhaltung (Wartungsplan/Zähler) – keine Fristfelder im Werkzeug anlegen.
- Trigger ändern: neue Migration mit `CREATE OR REPLACE FUNCTION`, `PFLICHT_TRIGGER` in `erp_pruefen` und die
  Trigger-Zähltests (Lohnvorbereitung, Personal, Schichtplanung) pflegen.
- Tests: `apps/werkzeuge/tests.py` (Anlage, Reservierung, Einsatz, Instandhaltung, Status, Trigger, Oberfläche,
  Rechte, Abfragebudget, Registrierung) und `apps/instandhaltung/tests.py` (`WerkzeugObjektTests`).

## 7. Grenzen

- Keine eigene REST-API und keine MCP-/Assistent-Anbindung für Werkzeuge (Instandhaltungs-API kennt das Feld
  `werkzeug`).
- Reservierung tagesgenau (keine Uhrzeiten/Schichten), keine automatische Reservierung aus Arbeitsplan oder
  Kapazitätsplanung, keine Werkzeug-Stückliste je Arbeitsplan.
- Keine Mengenführung (ein Datensatz = ein physisches Werkzeug); Sätze gleicher Werkzeuge werden einzeln angelegt.
- Kein Etikettendruck aus dem Modul (Werkzeugnummer per Scanner in der Listen-Suche nutzbar).
- Nutzung wird nur bei der Rückgabe manuell erfasst; keine automatische Übernahme von Hüben/Stück aus der
  Rückmeldung.
- Kosten (Anschaffung, Reparatur) werden nicht geführt – Anlagen bzw. Wartungsaufträge.
- Trigger nur für PostgreSQL.
