# Szenarioplanung (P6 / Feature D5)

Entwickleranleitung für `apps/szenarioplanung` (Menü **Szenarioplanung**, `/szenarioplanung/`). Anwenderhilfe:
`hilfe/szenarioplanung.md`, Betrieb: `deploy/INSTALLATION.md` Abschnitt 64. Spezifikation:
`docs/Feature_Agenda_P6.md`, Abschnitt D5.

## 1. Überblick

Die Szenarioplanung beantwortet **Was-wäre-wenn-Fragen** für die Fertigung: Was passiert mit den offenen
Fertigungsaufträgen, wenn ein Material später kommt, eine Zusatzschicht gefahren wird oder eine Maschine ausfällt?
Ein *Szenario* bündelt eine oder mehrere *Annahmen*; ein *Simulationslauf* rechnet die offenen Aufträge zweimal –
einmal als **Basis** (Ist-Stand) und einmal mit den Annahmen (**Szenario**) – und vergleicht Fertigstellung,
Endtermingefährdung und Auslastung.

Grundsätze:

1. **Klar als Simulation gekennzeichnet.** Jede Seite der App trägt ein gelbes Banner „SIMULATION“
   (`templates/szenarioplanung/_kopf.html`); Ergebnisse heißen durchgängig *Basis* und *Szenario*, nie *Plan*.
2. **Keine Änderung produktiver Daten.** `simulation.py` liest Fertigung, Stammdaten, Lager und Einkauf nur
   (ausschließlich `SELECT`, Test `NurLesendTest`). Arbeitsgänge werden nur im Speicher umterminiert; Belegungen,
   Planfelder, Ausfallzeiten, Betriebskalender, Bestellungen und Fibu bleiben unberührt. Geschrieben werden nur die
   eigenen Tabellen (Szenario, Annahme, Lauf, Protokoll). Es gibt bewusst **keine** Übernahme eines Szenarios in den
   produktiven Plan – Maßnahmen werden in den Fachmodulen umgesetzt (Ausfallzeit, Schichtmodell, Bestellung).
3. **Gleicher Algorithmus wie die Neuplanung.** Basis und Szenario verwenden den Planer der Kapazitätsplanung
   (`produktion.planung._Planer`, `_vorwaerts_planen`) mit begrenzter Kapazität. Damit zeigt der Vergleich nur die
   Wirkung der Annahmen, nicht Unterschiede zwischen Algorithmen.
4. **Nachvollziehbarkeit.** Jeder Lauf friert Annahmen, Datenstand und Ergebnis ein (Trigger: unveränderlich); ein
   abgeschlossenes Szenario hält Entscheidung und Entscheidungsgrundlage (Lauf) unveränderlich fest.
5. **Wiederverwendung.** Kennzahlen (Auslastungsquote, Rundung) über die Kennzahlenbibliothek A1
   (`apps.kennzahlen.formeln.quote/runden`), Auslastungsstufen 85 %/100 % wie Kapazitätsplanung und Engpassradar,
   Kalender (`produktion.kalender.Kalender`) mit Betriebskalender, Schichtmodellen und Ausfallzeiten.

## 2. Datenmodell

| Modell | Tabelle | Zweck |
|---|---|---|
| `Szenario` | `szenarioplanung_szenario` | Nummer (Nummernkreis `SZENARIO`, `SZ-JJJJ-NNNN`), Bezeichnung, Fragestellung, Betrachtungszeitraum `von`/`bis`, Status, Entscheidung, `entscheidungslauf`, `kopiert_von`, `annahmen_stand` |
| `Annahme` | `szenarioplanung_annahme` | Art (`MATERIAL`, `ZUSATZSCHICHT`, `AUSFALL`) mit Artikel/Bestellung/Verzug bzw. Arbeitsplatz/Zeitraum/Stunden je Tag |
| `Lauf` | `szenarioplanung_lauf` | Zeitpunkt, Benutzer, `annahmen` (Abbild), `ergebnis` (JSON), `hinweise`, Summen (Aufträge, später/früher, neu gefährdet, entlastet, größte Verschiebung), Dauer |
| `Protokoll` | `szenarioplanung_protokoll` | jede Änderung und jeder Lauf eines Szenarios |

`annahmen_stand` wird bei jeder Änderung der Annahmen bzw. des Betrachtungszeitraums gesetzt. Ein Lauf ist
**aktuell**, wenn `lauf.zeitpunkt >= szenario.annahmen_stand` (`services.lauf_aktuell`); nur mit aktuellem Lauf lässt
sich ein Szenario abschließen.

`Lauf.ergebnis`:

```text
{"stand": ISO-Zeitpunkt, "von": ..., "bis": ...,
 "auftraege": [{"id", "nummer", "artikel", "termin", "basis_ende", "szenario_ende", "basis_tag", "szenario_tag",
                "verschiebung_tage", "basis_gefaehrdet", "szenario_gefaehrdet", "geaendert", "grund"}],
 "arbeitsplaetze": [{"id", "code", "bezeichnung", "basis_kap_h", "basis_last_h", "basis_prozent", "basis_stufe",
                     "szenario_kap_h", "szenario_last_h", "szenario_prozent", "szenario_stufe", "geaendert"}]}
```

Checks: `sz_szenario_zeitraum` (`bis >= von`), `sz_annahme_zeitraum`. Indizes: `sz_szenario_status`
(Status, Anlage), `sz_prot_zeit`. Alle Fremdschlüssel auf Fachdaten sind `PROTECT` (Annahmen verhindern das Löschen
eines referenzierten Artikels, Arbeitsplatzes oder einer Bestellung).

## 3. Simulation (`simulation.py`)

`simulieren(von, bis, annahmen)` mit `annahmen` = Liste von `Annahme.abbild()`:

1. **Daten lesen** (konstante Abfragezahl, ca. 12): offene Fertigungsaufträge (`OFFENE_STATI`) in der Reihenfolge der
   Neuplanung (Endtermin → Starttermin → Nummer) mit Arbeitsgängen, Belegungen fixierter Arbeitsgänge ab gestern,
   offener Materialbedarf (`soll_menge > entnommen_menge`), freier Bestand (`Bestandsart.FREI`), offene
   Bestellpositionen (Typ Bestellung, offener Status, nicht erledigt, Restmenge > 0). Mehr als
   `ERP_SZENARIO_MAX_AUFTRAEGE` offene Aufträge → Fehlermeldung statt Lauf.
2. **Materialtermin je Auftrag** (`_materialtermine`): Bedarf je Artikel wird in Planungsreihenfolge kumuliert,
   zuerst aus freiem Bestand, dann aus offenen Bestellpositionen in Liefertermin-Reihenfolge gedeckt. Der
   Liefertermin der deckenden Position (+ Verzug aus Materialannahmen, die zu Artikel und ggf. Bestellung passen) ist
   der früheste Start des Auftrags. Material über einen offenen Unterauftrag zählt nicht. Ungedeckter Bedarf und
   Bestellungen ohne Liefertermin → Datenhinweis, keine Startgrenze. Die Basis verwendet dieselbe Regel ohne Verzug.
3. **Planen** (`_planen`): gemeinsames Belegungsbild je Lauf, vorbelegt mit den fixierten Belegungen; jeder Auftrag
   ab `max(jetzt, starttermin, materialtermin)` vorwärts mit begrenzter Kapazität. Nicht planbare Aufträge
   (`ProduktionFehler`) werden zurückgesetzt und als Hinweis gemeldet.
4. **Szenario-Kalender** (`SzenarioKalender`): überschreibt `Kalender.schicht()`. Zusatzschicht = + Stunden je Tag
   (auch an sonst freien Tagen; ohne Arbeitsplatz für alle *aktiven* Plätze), danach Ausfall = − Stunden je Tag bzw.
   ganztägig 0; Deckel 24 h. Bestehende Ausfallzeiten und Betriebskalender gelten unverändert weiter.
5. **Vergleich**: je Auftrag Ende Basis/Szenario (Kalendertage), Endtermin gefährdet (Ende nach `termin`), Grund
   („Material … erst ab …“, „Kapazitätsannahme an …“, „Folgeeffekt“, „nicht planbar“); je Arbeitsplatz Kapazität,
   Last und Quote im Betrachtungszeitraum. Summen: `verschoben`, `frueher`, `neu_gefaehrdet`, `entlastet`,
   `max_verschiebung_tage` (betragsmäßig größte Verschiebung mit Vorzeichen).

Die Basis ist selbst eine Simulation des Ist-Stands und kann vom produktiven Planstand abweichen (z. B. wenn die
letzte Neuplanung älter ist oder Material dort nicht als Startgrenze gilt). Hinweise nennen Aufträge ohne
Arbeitsgänge, ohne Endtermin, mit Arbeitsgängen ohne Arbeitsplatz oder ohne bisherige Terminierung.

## 4. Annahmen und Prüfungen (`services.annahme_pruefen`)

| Art | Pflicht | Optional | Prüfung |
|---|---|---|---|
| Materialverspätung | Material, Verzug (1–365 Kalendertage) | Bestellung (leer = alle offenen des Materials) | Bestellung muss das Material enthalten |
| Zusatzschicht | Zeitraum, Stunden je Tag (0 < h ≤ 24) | Arbeitsplatz (leer = alle aktiven) | Zeitraum ≤ `ERP_SZENARIO_MAX_TAGE` |
| Maschinenausfall | Arbeitsplatz, Zeitraum | Stunden je Tag (leer = ganztägig) | Zeitraum ≤ `ERP_SZENARIO_MAX_TAGE` |

Nicht benötigte Felder werden beim Speichern geleert. Höchstens `ERP_SZENARIO_MAX_ANNAHMEN` Annahmen je Szenario.

## 5. Statusmodell

```text
ENTWURF ──abschließen (Entscheidung + aktueller Lauf)──▶ ABGESCHLOSSEN (unveränderlich, nur kopieren)
   │  ▲
verwerfen │  wieder öffnen
   ▼  │
VERWORFEN
```

Kopieren (`services.kopieren`) legt aus jedem Status einen neuen Entwurf mit denselben Annahmen an (`kopiert_von`).
Szenarien werden nie gelöscht.

## 6. Integrität (Trigger, Migration 0002)

| Trigger | Tabelle | Wirkung |
|---|---|---|
| `sz_protokoll_unveraenderlich` | Protokoll | kein UPDATE/DELETE |
| `sz_lauf_unveraenderlich` | Lauf | kein UPDATE/DELETE |
| `sz_szenario_schutz` | Szenario | kein DELETE; Nummer und `erstellt_am` fest; ABGESCHLOSSEN vollständig unveränderlich |
| `sz_annahme_schutz` | Annahme | INSERT/UPDATE/DELETE nur bei Szenario im ENTWURF; `szenario_id` fest |

`erp_pruefen` erwartet damit **119** Trigger. Die Modelle `Lauf`/`Protokoll` verweigern zusätzlich `save()` auf
bestehende Zeilen und `delete()`. Die vier Modelle sind vom allgemeinen Audit-Log ausgenommen
(`apps/core/signals.py`, eigenes Protokoll).

## 7. Standardwerte (ohne Rückfrage gewählt)

| Wert | Standard | Ort |
|---|---|---|
| Höchstzahl offener Aufträge je Lauf | 2000 | `ERP_SZENARIO_MAX_AUFTRAEGE` |
| Längster Betrachtungs-/Annahmezeitraum | 366 Tage | `ERP_SZENARIO_MAX_TAGE` |
| Höchstzahl Annahmen je Szenario | 50 | `ERP_SZENARIO_MAX_ANNAHMEN` |
| Betrachtungszeitraum neuer Szenarien | heute bis heute + 27 Tage (4 Wochen) | `views.neu` |
| Verzug Materialverspätung | 1–365 Kalendertage | `services.annahme_pruefen` |
| Auslastungsstufen | > 85 % hoch, > 100 % überlastet | `produktion.planung.STUFE_*` |
| Planungsverfahren | vorwärts, begrenzte Kapazität, Reihenfolge der Neuplanung | `simulation._planen` |
| Rechnen | synchron im Request (kein Worker) | `views.rechnen` |
| Nummernkreis | `SZENARIO`, Präfix `SZ-`, jährlich | Migration 0003, `erp_grunddaten` |

## 8. Rechte und Oberfläche

Rechte-Modul **Szenarioplanung** (`szenarioplanung`): *lesen* = Liste, Szenario, Simulationsergebnis, Protokoll;
*aendern* = anlegen, kopieren, Kopfdaten bearbeiten, Annahmen pflegen, rechnen; *freigeben* = abschließen,
verwerfen, wieder öffnen; *anlegen*/*loeschen* nicht verwendet.

Profile (`apps/core/profile.py`, Kommentarblock D5): Administrator alle; Leitung L/AE/F; Fertigungsleitung und
Arbeitsvorbereitung L/AE; Sachbearbeiter Einkauf, Vertrieb, Qualitätsbeauftragter, Lagerist und Buchhaltung L;
„Nur Lesen“ L (über „*-verwaltung“); Produktion, Instandhaltung, Terminal, Hallenmonitor, Betriebsrat und die übrigen
Spezialprofile kein Recht (gezielt vergebbar).

| URL | View | Recht |
|---|---|---|
| `/szenarioplanung/` | `index` (Filter offen/abgeschlossen/verworfen/alle, Suche) | lesen |
| `/szenarioplanung/neu/` | `neu` | aendern |
| `/szenarioplanung/<pk>/` | `detail` (Annahmen, Läufe, Entscheidung, Protokoll) | lesen |
| `/szenarioplanung/<pk>/bearbeiten/` | Kopfdaten | aendern |
| `/szenarioplanung/<pk>/kopieren/` | POST | aendern |
| `/szenarioplanung/<pk>/annahme/neu/?art=…` | Annahme anlegen | aendern |
| `/szenarioplanung/<pk>/annahme/<id>/` (`/entfernen/`) | Annahme ändern bzw. entfernen (POST) | aendern |
| `/szenarioplanung/<pk>/rechnen/` | POST, Lauf festhalten | aendern |
| `/szenarioplanung/<pk>/status/` | POST `aktion` = `abschliessen`/`verwerfen`/`oeffnen` | freigeben |
| `/szenarioplanung/lauf/<pk>/` | Ergebnis (geänderte Aufträge, `?alle=1` alle; Arbeitsplätze; Hinweise) | lesen |
| `/szenarioplanung/protokoll/` | Protokoll aller Szenarien | lesen |

Ereignis `szenarioplanung.gerechnet` (`szenario`, `lauf`, `benutzer`) nach jedem Lauf. Listen bleiben im
Query-Budget (`apps/core/tests_performance.py`).

## 9. Erweitern

Neue Annahmeart:

1. `Annahme.Art` erweitern, Felder ggf. per Migration ergänzen, `Annahme.text()`/`abbild()` anpassen.
2. Prüfung in `services.annahme_pruefen`, Formularfelder in `forms.FELDER_JE_ART`.
3. Wirkung in `simulation.py`: Kapazität über `SzenarioKalender.schicht()`, Startgrenzen über
   `_materialtermine` bzw. einen eigenen Schritt vor `_planen`. **Nie** in Fachmodelle schreiben – der Test
   `NurLesendTest` prüft, dass ein Lauf nur `SELECT` auf Fachtabellen ausführt.
4. Grund je Auftrag im Vergleich ergänzen; Hilfe und Abschnitt 4 hier aktualisieren.

## 10. Grenzen

- Nur Vorwärtsplanung mit begrenzter Kapazität in der Reihenfolge der Neuplanung; keine Rückwärtsplanung, keine
  Prioritäts- oder Reihenfolgeänderung als Annahme.
- Material nur über freien Bestand und offene Bestellungen; Unteraufträge, Reservierungen, Wiederbeschaffungszeiten
  und Prognosen werden nicht simuliert; Bestellungen ohne Liefertermin ergeben keine Startgrenze.
- Zusatzschichten wirken als Stunden je Tag ohne Uhrzeitlage; „alle Arbeitsplätze“ gilt nur für aktive Plätze; keine
  Personal-, Qualifikations- oder Schichtplanprüfung.
- Keine Übernahme eines Szenarios in produktive Daten (bewusst); Maßnahmen werden in den Fachmodulen umgesetzt.
- Rechnen synchron im Request (Obergrenze 2000 offene Aufträge), kein Hintergrundauftrag.
- Abgeschlossene Szenarien lassen sich nicht wieder öffnen, nur kopieren.
- Keine Kostenbewertung (z. B. Zuschläge für Zusatzschichten), kein Dashboard-Widget, keine REST-API/MCP-Funktion.
- Trigger nur für PostgreSQL.
