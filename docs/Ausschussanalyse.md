# Ausschuss- und Nacharbeitsanalyse (P6 / Feature D1)

Entwickleranleitung für `apps/ausschuss` (Menü **Ausschussanalyse**, `/ausschuss/`).
Anwenderhilfe: `hilfe/ausschuss.md`, Betrieb: `deploy/INSTALLATION.md` Abschnitt 60. Spezifikation:
`docs/Feature_Agenda_P6.md`, Abschnitt D1.

## 1. Überblick

Das Modul wertet **Ausschuss und Nacharbeit aus den bestehenden Rückmeldungen der Fertigung** aus und ergänzt sie um
eine strukturierte Klärung:

1. **Analyse** – Summen, Ausschuss- und Nacharbeitsquote, Pareto (Anteil und kumulierter Anteil) gruppiert nach
   **Artikel, Produktionslinie, Arbeitsplatz, Fertigungsauftrag, Ausschussgrund, Fehlerart** oder **Tag / Kalenderwoche
   / Monat**; Filter Zeitraum, Linie, Arbeitsplatz, Artikel, Auftrag, Grund, Fehlerart; Drilldown je Gruppe in die
   Rückmeldungsliste; CSV-Export.
2. **Rückmeldungen mit Ausschuss/Nacharbeit** – Liste der betroffenen Rückmeldungen (Auftrag, Arbeitsgang,
   Arbeitsplatz, Mengen, Grund, Befundstatus), Filter „ohne Befund" als Arbeitsvorrat der Qualitätssicherung.
3. **Befund** je Rückmeldung – **Fehlerart** (Fehlerkatalog unterhalb der festen Ausschussgründe), **Ursache**,
   **Maßnahme**, Verknüpfung mit einem **8D-Report** (Prüfmittel & QS-Dokumentation, E6) und/oder einer
   **Lieferantenreklamation** (`qualitaet.Abweichung`); Workflow *In Klärung → Abgeschlossen* (Wiedereröffnen mit
   Grund), lückenloses Befundprotokoll.
4. **8D aus Befund** – legt einen internen 8D-Report über den bestehenden Dienst `pruefmittel.services.achtd_anlegen`
   an (Nummernkreis `ACHTD`), D2 aus Rückmeldung und Befund vorbelegt, D3 aus der Maßnahme.

Abnahmekriterien und Umsetzung:

| Kriterium | Umsetzung |
|---|---|
| Ursachen und Mengen nachvollziehbar | Mengen, Auftrag, Arbeitsgang, Arbeitsplatz, Zeitpunkt und Grund kommen unverändert aus `produktion.Rueckmeldung`; Befund mit Fehlerart, Ursache, Maßnahme, 8D/Reklamation; Drilldown von jeder Kennzahl bis zur einzelnen Rückmeldung; unveränderliches Befundprotokoll mit Vorher/Nachher; abgeschlossene Befunde per Trigger geschützt |
| Keine Doppelführung mit der bestehenden Qualitätserfassung | **keine eigenen Mengenfelder**; Ausschussgrund bleibt in der Rückmeldung (die Fehlerart verfeinert ihn nur und muss dazu passen); 8D-Reports und Lieferantenreklamationen werden verknüpft, nicht kopiert; Quoten mit denselben Formeln wie Kennzahl „Ausschussquote" (A1) – per Test geprüft |

**Geprüfte Bestandsfunktionen (Agenda: „Verknüpfung prüfen")**

| Bestand | Ergebnis |
|---|---|
| `produktion.Rueckmeldung` (Gut/Ausschuss/Nacharbeit, `ausschuss_grund` mit 6 festen Gründen) | einzige Mengenquelle; Grund bleibt dort führend |
| Kennzahl „Ausschussquote" (A1, `apps.kennzahlen`, auch Reporting-Kachel) | gleiche Formel, Gesamtquote ohne Grund-/Fehlerartfilter identisch (Test `test_konsistent_mit_kennzahl_ausschussquote`) |
| `pruefmittel.AchtDReport` (8D, E6) | Verknüpfung per Fremdschlüssel; Anlage über `achtd_anlegen` (Nummernkreis, GoBD-Trigger des 8D unverändert); ein 8D kann mehrere Befunde bündeln |
| `qualitaet.Abweichung` (Lieferantenreklamation mit 8D-Feldern) | optionale Verknüpfung bei Materialfehlern vom Lieferanten; Mengen/Kosten bleiben in der Abweichung |
| `hallenmonitor.Produktionslinie` (A2) | Linie über die Arbeitsplatz-Zuordnung; keine eigene Linienpflege |

## 2. Datenmodell

Migrationen: `0001_initial` (Tabellen), `0002_trigger` (PostgreSQL-Trigger), `0003_fehlerkatalog`
(Standard-Fehlerkatalog, idempotent).

| Modell / Tabelle | Inhalt |
|---|---|
| `Fehlerart` / `ausschuss_fehlerart` | `code` (eindeutig), `bezeichnung`, `grund` (einer der Rückmeldungsgründe MATERIAL/MASS/BEARBEITUNG/EINRICHTEN/BESCHAEDIGUNG/SONSTIGES), `beschreibung`, `reihenfolge`, `aktiv` |
| `Befund` / `ausschuss_befund` | `rueckmeldung` (1:1, PROTECT), `fehlerart`, `ursache`, `massnahme`, `achtd` → `pruefmittel_achtdreport`, `abweichung` → `qualitaet_abweichung`, `status` (OFFEN/ABGESCHLOSSEN), `erstellt_am/_von`, `geaendert_am`, `abgeschlossen_am/_von` – **keine Mengen** |
| `Befundprotokoll` / `ausschuss_befundprotokoll` | `befund`, `zeitpunkt`, `benutzer`, `aktion` (ANGELEGT/GEAENDERT/ABGESCHLOSSEN/WIEDEREROEFFNET/ACHTD), `aenderungen` (JSON `{Feld: [vorher, nachher]}`), `text` |

Fachregeln (`services.py`):

- Befunde nur für Rückmeldungen mit Ausschuss > 0 oder Nacharbeit > 0; **genau ein Befund je Rückmeldung**.
- Bei Ausschuss muss `fehlerart.grund` dem `ausschuss_grund` der Rückmeldung entsprechen. Ist der Grund falsch
  erfasst, wird er in der Rückmeldung korrigiert (Produktion), nicht im Befund.
- Inaktive Fehlerarten sind für neue Befunde gesperrt; bestehende Befunde behalten sie.
- Abschluss nur mit Ursache **und** Maßnahme; Wiedereröffnen nur mit Grund (im Protokoll).
- Befunde werden nie gelöscht (`delete()` verboten, Trigger).

## 3. Rechenregeln

| Größe | Formel |
|---|---|
| gefertigt | Σ Gut + Σ Ausschuss (alle Rückmeldungen im Filter) |
| Ausschussquote | Σ Ausschuss / gefertigt × 100 (2 Nachkommastellen) – Nacharbeit zählt nicht als Ausschuss |
| Nacharbeitsquote | Σ Nacharbeit / gefertigt × 100 |
| Anteil / kumuliert | Ausschuss (bzw. Nacharbeit) der Gruppe / Gesamtsumme × 100, kumuliert in Sortierreihenfolge (Pareto) |
| Befundquote | Rückmeldungen mit Befund / betroffene Rückmeldungen × 100 |
| wirksamer Grund | `ausschuss_grund` der Rückmeldung, sonst (reine Nacharbeit) Grund der Fehlerart des Befunds, sonst „Ohne Befund / ungeklärt" |

- Der **Nenner** wird immer über alle Rückmeldungen der Gruppe gebildet – auch bei Grund-/Fehlerartfilter. Bei
  Gruppierung nach Grund oder Fehlerart ist der Nenner die gesamte gefertigte Menge des Filters (Quote = Beitrag des
  Grunds zur Gesamtquote, Summe der Zeilen = Gesamtquote).
- **Linie:** Ein Arbeitsplatz kann mehreren Produktionslinien zugeordnet sein; dann erscheint seine Menge bei jeder
  dieser Linien (Hinweis in der Oberfläche). Die Summenzeile zählt jede Rückmeldung nur einmal.
- **Zeitraum** über `Rueckmeldung.zeitpunkt` (lokale Kalendertage, `produktion.services._zeitraum`); Wochen nach ISO.
- Abfragen: `auswerten()` braucht unabhängig von der Datenmenge höchstens 5 Aggregat-Abfragen (Summen Nenner/Zähler,
  Gruppen Nenner/Zähler, Bezeichnungen); alle Seiten liegen unter `BUDGET_QUERIES_LISTE` (Test und
  `tests_performance`).

## 4. Integrität (Trigger)

Trigger (Migration 0002, nur PostgreSQL; `erp_pruefen` prüft sie als Pflicht-Trigger, gesamt **107**):

| Trigger | Regel |
|---|---|
| `ausschuss_befund_schutz` | Befunde nicht löschbar; Rückmeldung unveränderlich; abgeschlossene Befunde unveränderlich – erlaubt ist nur das Wiedereröffnen ohne gleichzeitige Inhaltsänderung |
| `ausschuss_protokoll_unveraenderlich` | Befundprotokoll nur fortschreibbar |
| `ausschuss_fehlerart_schutz` | Code und Grund einer Fehlerart unveränderlich, sobald Befunde darauf verweisen |

Das Befundprotokoll ist in `apps/core/signals.py` vom generischen Änderungsprotokoll ausgeschlossen (eigenes
Protokoll); Befund und Fehlerart laufen weiterhin über das Audit-Log. Lagerjournal, GoBD-Hashkette und die
Rückmeldungen selbst werden nicht berührt (das Modul schreibt keine Rückmeldungen).

## 5. Standardwerte (ohne Rückfrage gewählt)

| Thema | Standard | Einstellung |
|---|---|---|
| Zeitraum | letzte 30 Tage bis heute | `ERP_AUSSCHUSS_STANDARD_TAGE` |
| längster Zeitraum | 366 Tage je Auswertung | `ERP_AUSSCHUSS_MAX_ZEITRAUM_TAGE` |
| Gruppen | höchstens 200 Zeilen in Anzeige und CSV (Rest als Hinweis „weitere") | `ERP_AUSSCHUSS_MAX_ZEILEN` |
| Gruppierung / Bezug | Artikel, Pareto nach Ausschuss | – |
| Fehlerkatalog | 15 Fehlerarten (2–4 je Grund, z. B. `MASS-UEBER`, `BEA-GRAT`, `EIN-ERST`, `SON-SONST`) | Stammdaten |
| Befundpflicht | keine – Befunde sind freiwillig; „ohne Befund" zeigt den Arbeitsvorrat | – |
| 8D aus Befund | Art *intern*, Titel „Ausschuss <Fehlerart> – <Artikel>", Referenz = Auftragsnummer | – |
| CSV | Semikolon, UTF-8 mit BOM, Dezimalkomma | – |

Die Einstellungen sind optionale Django-Settings (keine `.env`-Pflicht); ohne Eintrag gelten die Standards.

## 6. Rechte und Oberfläche

Rechte-Modul `ausschuss` (Modulabgleich bei `migrate`):

| Aktion | erlaubt |
|---|---|
| lesen | Analyse, Rückmeldungsliste, Befunde, Protokoll, Fehlerkatalog, CSV-Export |
| anlegen | Befunde erfassen, Fehlerarten anlegen |
| aendern | offene Befunde bearbeiten, Fehlerarten ändern |
| freigeben | Befunde abschließen/wiedereröffnen; **8D aus Befund** zusätzlich *Prüfmittel & QS – anlegen* |
| loeschen | Fehlerarten löschen (nur ohne Befunde, PROTECT) |

Profile (`apps/core/profile.py`): Qualitätsbeauftragter alle; Fertigungsleitung lesen/anlegen/ändern/freigeben;
Produktion lesen/anlegen/ändern; Leitung lesen/freigeben; Arbeitsvorbereitung lesen; *Nur Lesen* lesen;
Terminal, Hallenmonitor, Betriebsrat keine. Verweise auf Auftrag, 8D-Report und Reklamation erscheinen nur bei
Leserecht im Zielmodul.

Seiten (`urls.py`): `/ausschuss/` (Analyse, `?format=csv`), `rueckmeldungen/`, `rueckmeldungen/<id>/befund/`,
`befunde/`, `befunde/<id>/` (+ `bearbeiten/`, `abschliessen/`, `wiedereroeffnen/`, `8d/`), `fehlerarten/`
(generische Stammdatenmaske). Mobil geprüft (`tests_ui/mobil_check.py`).

**Datenschutz / Betriebsrat:** Das Feld `Rueckmeldung.mitarbeiter` wird weder gelesen noch angezeigt; es gibt keine
Gruppierung, keinen Filter und keinen Export je Person (per Test geprüft). Benutzer an Befund und Protokoll dienen nur
der Nachvollziehbarkeit.

## 7. Erweitern

- Neue Gruppierung: `GRUPPIERUNGEN` und `_SCHLUESSEL` ergänzen, Bezeichnung/Drilldown in `_bezeichnungen`; die
  Abfragezahl muss konstant bleiben (Test `test_abfragebudget`). Keine personenbezogenen Gruppierungen.
- Neuer Ausschussgrund: nur in `produktion.Rueckmeldung.Grund` (eigene Migration der Produktion), danach Fehlerarten
  dazu anlegen – das Modul übernimmt die Gründe automatisch.
- Trigger ändern: neue Migration mit `CREATE OR REPLACE FUNCTION`, `PFLICHT_TRIGGER` in `erp_pruefen` pflegen.
- Tests: `apps/ausschuss/tests.py` (Auswertung, Kennzahl-Konsistenz, Befund-Workflow, Trigger, 8D, CSV, Oberfläche,
  Rechte, Abfragebudget, Registrierung).

## 8. Grenzen

- **Keine eigene Mengenerfassung:** Falsche Mengen oder Gründe werden in der Rückmeldung korrigiert (Storno/Korrektur
  der Produktion); der Befund ändert keine Mengen.
- Ein Befund je Rückmeldung; mehrere Fehlerarten in einer Rückmeldung → Rückmeldung aufteilen oder Hauptfehler
  wählen und Rest in der Ursache beschreiben.
- Reine Nacharbeit hat keinen Grund in der Rückmeldung; sie gilt bis zum Befund als „ungeklärt".
- Linie nur über die Arbeitsplatz-Zuordnung der Produktionslinien (A2); Mehrfachzuordnung führt zu Mehrfachanzeige
  in der Linien-Gruppierung.
- Keine Kosten-/Wertbewertung des Ausschusses, keine Schicht-Gruppierung, keine Diagramme (Pareto als Tabelle mit
  Anteil/kumuliert), keine Benachrichtigung, keine REST-API, keine MCP-/Assistent-Anbindung.
- Wareneingangs- und Lieferantenqualität (`qualitaet`) sowie Prüfmerkmale fließen nicht in die Mengen ein – nur als
  Verknüpfung.
- Trigger nur für PostgreSQL.
