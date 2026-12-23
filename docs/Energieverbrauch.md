# Energie- und Medienverbrauch (P6 / Feature D6)

Entwickleranleitung für `apps/energie` (Menü **Energie & Medien**, `/energie/`). Anwenderhilfe: `hilfe/energie.md`,
Betrieb: `deploy/INSTALLATION.md` Abschnitt 65. Spezifikation: `docs/Feature_Agenda_P6.md`, Abschnitt D6.

## 1. Überblick

Agenda D6: *Verbrauch zunächst manuell je Auftrag oder Anlage erfassen; Einheit, Datenquelle und Zuordnungsmethode
dokumentieren; automatische Messwerte als spätere Ergänzung vorsehen. Abnahme: Erfasste Werte nachvollziehbar;
Schätzungen als solche gekennzeichnet.*

Umsetzung:

1. **Manuelle Erfassung** in drei Arten – Menge (Messgerät, Versorgerrechnung, Schätzung), Zählerablesung
   (Messstelle, Vorstand, Faktor) und Berechnung aus Nennleistung (kW × h × Lastfaktor) – je
   **Fertigungsauftrag, Arbeitsplatz und/oder Anlage** (mindestens ein Bezug, DB-Constraint `en_erf_bezug`).
2. **Dokumentation je Erfassung:** Einheit (vom Medium kopiert und in der Erfassung gespeichert), Datenquelle,
   Zuordnungsmethode, Zeitraum, Messstelle, Zählerstände bzw. Berechnungsangaben (`berechnung`, JSON), Bemerkung,
   Erfasser und Zeitpunkt.
3. **Schätzkennzeichnung:** `geschaetzt` ist bei Datenquelle `SCHAETZUNG`/`BERECHNUNG` zwingend wahr
   (Constraint `en_erf_schaetzquelle`) und verlangt eine Grundlage (`en_erf_schaetzgrundlage`). Jede Liste, das
   Detail und die Auswertung (Schätzanteil) zeigen das Kennzeichen.
4. **Nachvollziehbarkeit:** Erfassungen sind per Trigger unveränderlich und nicht löschbar; Korrektur = Storno mit
   Grund + Neuerfassung. Alle Vorgänge stehen im unveränderlichen Energieprotokoll.
5. **Zuordnung auf Aufträge:** Erfassungen an Arbeitsplatz/Anlage lassen sich nach Vorgabezeit, Gutmenge oder
   manuell auf Fertigungsaufträge aufteilen; Aufteilungen sind eigene Erfassungen mit Verweis `quelle` und zählen in
   Summen nicht doppelt.
6. **Automatische Messwerte vorgesehen:** Datenquelle `AUTOMATISCH` und `Messstelle.externe_kennung` existieren,
   manuelles Erfassen mit `AUTOMATISCH` wird abgelehnt (siehe Abschnitt 9).

Fertigung, Stammdaten, Anlagen und Instandhaltung werden nur gelesen. Es gibt keine Buchungen (Fibu, Lager,
Kostenrechnung).

## 2. Mess- und Zuordnungsregeln (Standardwerte, ohne Rückfrage gewählt)

Die Agenda nennt als Abhängigkeit „Mess- und Zuordnungsregeln festlegen“. Ausgeliefert werden folgende Regeln:

| Thema | Regel |
|---|---|
| Einheiten | je Medium genau eine Einheit aus kWh, MWh, m³, Nm³, l, kg, t; die Erfassung speichert die Einheit mit. Keine Umrechnung zwischen Einheiten (Faktor der Messstelle rechnet Zählerwerte in die Medieneinheit um). |
| Standardmedien | Strom kWh, Erdgas m³, Wasser m³, Druckluft Nm³, Wärme/Fernwärme kWh – ohne Verrechnungspreis. |
| Zeitraum | jede Erfassung hat `von`–`bis` (höchstens `ERP_ENERGIE_MAX_TAGE` = 366 Tage, nicht in der Zukunft). Auswertungen ordnen eine Erfassung vollständig dem Datum **`bis`** zu (keine zeitanteilige Verteilung). |
| Datenquellen | `ZAEHLER` (gemessen), `MESSGERAET` (gemessen), `RECHNUNG` (gemessen, optional als geschätzt markierbar, z. B. Abschlag), `BERECHNUNG` und `SCHAETZUNG` (immer Schätzung), `AUTOMATISCH` (vorgesehen). |
| Schätzung | Kennzeichen `geschaetzt` + Pflichtgrundlage; Berechnungen speichern die Formel als Grundlage. Aufteilungen erben Kennzeichen und Grundlage. |
| Zählerablesung | Verbrauch = (Stand neu − Stand alt) × Faktor, Stand neu > Stand alt. Vorstand = `stand_neu` der jüngsten gültigen Ablesung; Zeitraumbeginn = Tag nach deren `bis`. Abweichender Vorstand nur mit Hinweis (Zählertausch). Medium und Faktor einer Messstelle sind nach der ersten Erfassung fest. |
| Bezug | mindestens Auftrag, Arbeitsplatz oder Anlage; bei Ablesung ohne Bezug wird der Bezug der Messstelle übernommen. Aufträge nur ab Status *freigegeben* (nicht Entwurf/storniert). |
| Zuordnung | `DIREKT` (am Bezugsobjekt gemessen/erfasst) oder `PAUSCHAL` (Schlüssel, z. B. Hallenanteil) bei der Erfassung; `LAUFZEIT`, `MENGE`, `MANUELL` nur für Aufteilungen (Constraint `en_erf_aufteilung_quelle`). |
| Aufteilung | Vorschlag: Aufträge mit Rückmeldungen am Arbeitsplatz der Erfassung im Zeitraum; Vorgabezeit = Rüstzeit (einmal je Arbeitsgang) + Stückzeit × rückgemeldete Gutmenge, in Stunden. Schlüsselaufteilungen verteilen die **gesamte** Menge (nur solange nichts aufgeteilt ist), Rundung auf 4 Stellen, Rest an den größten Anteil – Summe exakt. Manuell: Mengen direkt, Summe ≤ Rest. Höchstens `ERP_ENERGIE_MAX_AUFTEILUNG` = 200 Aufträge. |
| Doppelerfassung | Hinweis (keine Sperre) bei überlappendem Zeitraum für gleiches Medium und gleichen Bezug (ohne Aufteilungen). |
| Kosten | `Medium.preis_je_einheit` ist ein Richtwert für die Auswertung, keine Buchung, nicht historisiert (aktueller Preis × Menge). |
| Korrektur | nur Storno mit Grund (inkl. gültiger Aufteilungen) und Neuerfassung. |

## 3. Datenmodell

| Modell | Tabelle | Zweck |
|---|---|---|
| `Medium` | `energie_medium` | Code (unique), Bezeichnung, Einheit, Verrechnungspreis (optional), Beschreibung, Reihenfolge, aktiv |
| `Messstelle` | `energie_messstelle` | Code, Bezeichnung, Medium, Arbeitsplatz/Anlage (optional), Standort, Zählernummer, Faktor (> 0), externe Kennung, aktiv |
| `Erfassung` | `energie_erfassung` | Nummer (`ENERGIE`, `EN-JJJJ-NNNNN`), Medium, Menge (> 0), Einheit, von/bis, Auftrag/Arbeitsplatz/Anlage, Messstelle, Datenquelle, Zuordnung, geschätzt + Grundlage, Zählerstände, Berechnung (JSON), `quelle` (Aufteilung von) + Schlüsselwert, Status (gültig/storniert) mit Grund, Erfasser/Zeitpunkt |
| `Protokoll` | `energie_protokoll` | Zeitpunkt, Aktion (erfasst, aufgeteilt, storniert, Medium, Messstelle), Erfassung/Bezug, Benutzer, Text |

Indizes: `en_erf_medium_bis`, `en_erf_status_bis`, `en_prot_zeit`. Fremdschlüssel auf Fertigung, Stammdaten und
Anlagen mit `PROTECT` und `related_name="+"` (keine Rückwärtsrelationen in fremden Apps).

Abgrenzung Instandhaltung: `instandhaltung.Zaehler` führt Betriebsstunden/Stückzahlen für Wartungsintervalle und
bleibt unverändert. Energiemessstellen sind ein eigenes Modell mit demselben Bezugsprinzip (Arbeitsplatz oder
Anlage).

## 4. Dienste (`services.py`)

- `erfassen(benutzer, *, medium, datenquelle, bis, …)` → `(Erfassung, Hinweise)`; wirft `EnergieFehler` mit
  deutscher Meldung. Zählerablesungen sperren die Messstelle (`select_for_update`), damit parallele Ablesungen den
  Vorstand nicht doppelt verwenden. Ereignis `energie.erfasst`.
- `berechnen_menge(medium, leistung_kw, laufzeit_h, lastfaktor)` – nur kWh/MWh.
- `aufteilbar`, `aufteilungsvorschlag` (konstant eine Abfrage), `aufteilen(erf, methode, zeilen)`, `aufgeteilt`.
- `stornieren(erf, grund)` – inkl. gültiger Aufteilungen.
- `auswertung(von, bis, medium=None)` – Summen je Medium (ohne Aufteilungen), Arbeitsplatz, Anlage (ohne
  Aufteilungen) und Auftrag (direkt + Aufteilungen, Verbrauch je Gutstück); Schätzanteil über die
  Kennzahlenbibliothek (`apps.kennzahlen.formeln.quote/runden`).
- `medium_speichern`, `messstelle_speichern` – mit Protokoll; Code/Einheit bzw. Medium/Faktor fest nach erster
  Erfassung.

## 5. Integrität (Trigger, Migration 0002)

| Trigger | Tabelle | Wirkung |
|---|---|---|
| `en_protokoll_unveraenderlich` | `energie_protokoll` | kein UPDATE/DELETE |
| `en_erfassung_schutz` | `energie_erfassung` | kein DELETE; alle erfassten Werte unveränderlich; einzige Statusänderung GUELTIG → STORNIERT mit Grund und Zeitpunkt; Storno endgültig; nur Benutzerverweise (`ON DELETE SET NULL`) dürfen sich ändern |
| `en_medium_schutz` | `energie_medium` | Code und Einheit fest, sobald Erfassungen existieren |

`erp_pruefen` führt alle drei als Pflicht-Trigger (gesamt 122). Zusätzlich verhindern `Protokoll.save/delete` die
Änderung auf ORM-Ebene. Medien, Messstellen, Erfassungen und Protokoll sind in `apps/core/signals.AUSGESCHLOSSEN`
(eigenes Protokoll statt allgemeinem Audit-Log).

## 6. Rechte und Oberfläche

Rechte-Modul `energie`: *lesen* (alles ansehen), *anlegen* (erfassen, aufteilen), *ändern* (Medien, Messstellen),
*löschen* (stornieren), *freigeben* (nicht verwendet). Profile siehe `apps/core/profile.py` und INSTALLATION.md
Abschnitt 65.

| URL | Inhalt | Recht |
|---|---|---|
| `/energie/` | Erfassungen mit Filtern (Status, Medium, Datenquelle, Messart gemessen/geschätzt, Suche, `?auftrag=`, `?arbeitsplatz=`, `?anlage=`, `?messstelle=`) | lesen |
| `/energie/neu/?art=menge\|ablesung\|berechnung` | Erfassen | anlegen |
| `/energie/<pk>/` | Detail mit Aufteilungen, Doppelerfassungshinweis, Storno, Protokoll | lesen |
| `/energie/<pk>/aufteilen/` | Aufteilen (Vorschlag + 5 manuelle Zeilen) | anlegen |
| `/energie/<pk>/stornieren/` | POST `grund` | löschen |
| `/energie/auswertung/` | Auswertung (`von`, `bis`, `medium`; höchstens drei Jahre) | lesen |
| `/energie/medien/`, `/energie/medien/neu/`, `/energie/medien/<pk>/` | Medien | lesen / ändern |
| `/energie/messstellen/` (`?alle=1`), `/energie/messstellen/neu/`, `/energie/messstellen/<pk>/` | Messstellen | lesen / ändern |
| `/energie/protokoll/` (`?aktion=`) | Protokoll | lesen |

Alle Listen bleiben im Abfragebudget (`apps/core/tests_performance.py`, Test `OberflaecheTests.test_abfragebudget`).

## 7. Tests

`apps/energie/tests.py`: Erfassen je Datenquelle, Schätzpflichten, Zählerablesung mit Vorstand/Faktor,
Prüfungen, Doppelerfassungshinweis, Ereignis, Aufteilung (Vorschlag, Rundungsrest, manueller Rest, Storno),
Auswertung ohne Doppelzählung und mit Schätzanteil/Kosten, Trigger, Oberfläche, Rechte, Abfragebudget,
Registrierung.

## 8. Konfiguration

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_ENERGIE_MAX_TAGE` | 366 | längster Verbrauchszeitraum einer Erfassung |
| `ERP_ENERGIE_MAX_AUFTEILUNG` | 200 | Höchstzahl Aufträge je Aufteilung |

## 9. Erweitern

**Automatische Messwerte** (Agenda E1/E2, MES/OPC UA):

1. Adapter liest Zählerstände bzw. Intervallwerte je Datenpunkt und findet die Messstelle über
   `Messstelle.externe_kennung`.
2. Neuer Dienst (z. B. `services.automatisch_erfassen`) legt Erfassungen mit `datenquelle=AUTOMATISCH`,
   `geschaetzt=False` an – die heutige Sperre in `erfassen()` gilt nur für manuelle Eingaben und wird dort durch einen
   eigenen Pfad ersetzt. Ersatzwerte bei Lücken als `SCHAETZUNG` mit Grundlage („Ersatzwert Lücke …“) erfassen.
3. Verdichtung (z. B. Tageswerte) statt Einzelwerte speichern, um die Tabelle klein zu halten; Hintergrundjob über
   `apps.jobs`.

**Kennzahl in der Kennzahlenbibliothek:** z. B. „Energie je Gutstück“ als Registry-Eintrag in
`apps/kennzahlen/registry.py` (heute bewusst nicht ergänzt, da Registry-Tests und der Hallenmonitor die Liste
fest erwarten); die Formel liefert bereits `services.auswertung()` (`je_stueck`).

**Weitere Ideen:** CO₂-Faktoren je Medium (Emissionsbericht), historisierte Verrechnungspreise, Übernahme in die
Nachkalkulation, zeitanteilige Monatsverteilung, Dashboard-Widget.

## 10. Grenzen

- Keine automatische Messwertübernahme (vorgesehen, siehe 9).
- Keine zeitanteilige Verteilung über Monats-/Zeitraumgrenzen; Zuordnung nach `bis`.
- Keine Einheitenumrechnung zwischen Medien; Kosten nur als Richtwert mit aktuellem Preis.
- Aufteilungsvorschlag nur für Arbeitsplätze (Anlagen haben keine Rückmeldungen) – bei Anlagen manuell aufteilen.
- Keine Buchung (Fibu/Kostenrechnung), keine Übernahme in Kalkulation, keine REST-/MCP-Funktion, kein Widget.
- Trigger nur für PostgreSQL.
