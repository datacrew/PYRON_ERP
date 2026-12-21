# Produktions-Engpassradar (P6 / Feature A4)

Entwickleranleitung für `apps/engpassradar` (Menü **Engpassradar**, `/engpassradar/`). Anwenderhilfe:
`hilfe/engpassradar.md`, Betrieb: `deploy/INSTALLATION.md` Abschnitt 51. Spezifikation: `docs/Feature_Agenda_P6.md`,
Abschnitt A4.

## 1. Überblick

Das Radar zeigt **gefährdete Fertigungsaufträge** im gewählten Zeitraum und benennt je Befund

- die **Ursache** im Klartext (z. B. „M-4711 Blech: Fehlmenge 5 Stk (frei 20 Stk, Bedarf kumuliert 25 Stk bis
  03.03.2027) – offene Bestellung EK-2026-00003 kommt erst nach dem Bedarfstermin“),
- die **Datenquelle** („Lagerbestand (frei) und offene Bestellungen“) mit **Verweis** auf die Quelle
  (Artikel im Lager, Bestellung, Kapazitätsübersicht, Ausfallzeiten, Kundenauftrag, Änderungsantrag, Störmeldungen,
  Plantafel, Fertigungsauftrag),
- den **Datenstand** (z. B. Zeitpunkt der Terminierung, letzte Bestandsbewegung, Meldezeitpunkt der Störung).

Abnahmekriterien und Umsetzung:

| Kriterium | Umsetzung |
|---|---|
| Ursache je Engpass nachvollziehbar | Jeder Befund hat `text`, `quelle`, `links`, `datenstand`; Tests prüfen Text und Quelle je Ursachenart |
| veraltete/unvollständige Daten gekennzeichnet | Datenhinweise „unvollständig“/„veraltet“ je Auftrag, veraltete Befunde mit Kennzeichen; fehlende Werte nie als 0 |
| Radar verändert keine Planungsdaten | Keine Modelle, keine POST-Aktionen; Test prüft, dass keine INSERT/UPDATE/DELETE-Anweisung abgesetzt wird |
| ≤ 15 Abfragen je Ansicht, p95 < 300 ms | Gebündelte Abfragen (konstant, unabhängig von der Auftragszahl), Ergebnis-Cache 120 s; Tests in `BudgetTests` und `apps/core/tests_performance.py` |

**Keine Migrationen, keine Tabellen, keine neuen Pakete, keine REST-Endpunkte.** Einzige Änderung an bestehendem Code:
`apps/produktion/kalender.py` erhält die lesende Methode `Kalender.ausfaelle(ap, tag)` (Ausfallzeiten eines
Arbeitsplatzes an einem Tag aus dem bereits geladenen Fenster, ohne zusätzliche Abfrage).

## 2. Aufbau

| Datei | Inhalt |
|---|---|
| `apps/engpassradar/services.py` | `RadarFilter`, `auswerten()` (alle Regeln), `berechnen()` (mit Cache), `filtern()`, `zusammenfassung()`, Standardwerte |
| `apps/engpassradar/forms.py` | `FilterForm` (GET): Von/Bis, Linie, Auftrag/Erzeugnis, Ursache, Schwere, „Nur meine Aufträge“, „Auch Aufträge ohne Befund“ |
| `apps/engpassradar/views.py` | `index` – Übersicht; Verweise werden nur aufgelöst, wenn der Benutzer im Zielmodul lesen darf |
| `templates/engpassradar/index.html` | Übersicht (Kennzahlen-Badges, Tabelle mit Ursachen, Quelle, Datenstand, Datenhinweisen; mobil als Karten) |
| `apps/engpassradar/tests.py` | 30 Tests (eigene Testaufträge `ERTX-…` auf eigenem Arbeitsplatz/Artikeln) |

### Ablauf einer Auswertung

1. `RadarFilter(von, bis, linie_id, auftrag).begrenzt()` – vertauschte Daten werden getauscht, Zeitraum auf
   `MAX_ZEITRAUM_TAGE` begrenzt.
2. `_auftraege()` – **eine Abfrage**: Entwürfe und offene Aufträge (Freigegeben, In Arbeit, Teilgefertigt), die bis
   „Bis“ beginnen (geplanter Start, sonst Starttermin, sonst Endtermin) und nicht vor „Von“ beendet sind;
   überfällige Aufträge sind immer dabei. Linienfilter über die Arbeitsplätze der Produktionslinie (A2) in den
   Auftragsarbeitsgängen bzw. – bei Entwürfen – im Arbeitsplan. Höchstens `MAX_AUFTRAEGE` (Kennzeichen
   „abgeschnitten“).
3. Regeln `_regel_termin`, `_regel_kundentermine`, `_regel_freigabe`, `_regel_kapazitaet`, `_regel_material` – jede
   lädt ihre Daten gebündelt für alle Aufträge.
4. Ergebnis als cachefähiges Dict (nur Grundtypen); Sortierung nach Schwere, dann Endtermin.
5. In der View: `filtern()` (Ursache, Schwere, „nur meine“, Standard: nur Aufträge mit Befund oder Datenhinweis)
   und `_links_aufloesen()`.

## 3. Prüfregeln

| Ursache | Regel | Schwere | Datenquelle |
|---|---|---|---|
| **Termin** | Endtermin überschritten | kritisch | Fertigungsauftrag |
| | geplantes Ende (Terminierung) nach Endtermin | kritisch | Fertigungsauftrag / Kapazitätsplanung |
| | weniger als `PUFFER_TAGE` zwischen geplantem Ende und Endtermin | Warnung | Fertigungsauftrag / Kapazitätsplanung |
| | Liefertermin der verknüpften, offenen Kundenauftragsposition überschritten bzw. vor geplantem Ende (ohne Terminierung: Endtermin) | kritisch | Kundenauftrag (Vertrieb) |
| | Puffer bis Kundenliefertermin < `PUFFER_TAGE` | Warnung | Kundenauftrag (Vertrieb) |
| | Planrückstand: offener Arbeitsgang mit geplantem Ende in der Vergangenheit | Warnung (veraltet) | Kapazitätsplanung (Plantermine) |
| **Kapazität** | Belegung des Arbeitsgangs an Tagen mit Überlast (> 100 %, gleiche Stufe wie die Kapazitätsübersicht `STUFE_UEBER`) bzw. Belastung ohne Kapazität; Ausfallzeiten des Tages werden als Ursache genannt | kritisch | Belegungen, Schichtmodell, Betriebskalender, Ausfallzeiten |
| | offene Störmeldung (Neu/In Arbeit) am Arbeitsplatz eines offenen Arbeitsgangs im Zeitraum | kritisch bei „Maschine steht“, sonst Warnung | Störmeldung (Instandhaltung) |
| **Freigabe** | Auftrag im Entwurf; Start (Starttermin, sonst Endtermin) innerhalb `FREIGABE_VORLAUF_TAGE` oder überschritten | kritisch, sonst Warnung | Fertigungsauftrag (Status) |
| | offener Änderungsantrag (Entwurf/Beantragt) zum Erzeugnis | kritisch bei Priorität „Sofort“, sonst Warnung | Änderungsantrag (Änderungswesen) |
| **Material** | offener Bedarf, **kumuliert in Bedarfsreihenfolge über alle offenen Aufträge** (wie das Widget „Materialhinweise“), gegen freien Lagerbestand: | | Lagerbestand (frei), offene Bestellungen |
| | – gedeckt durch rechtzeitige Bestellungen (Liefertermin ≤ Bedarfstermin) | kein Befund | |
| | – nur durch überfällige Bestellungen gedeckt | Warnung (veraltet) | |
| | – Bestellungen kommen erst nach dem Bedarfstermin | Warnung | |
| | – ungedeckt | kritisch | |
| | Unterauftrag (Material über Fertigungsauftrag gedeckt) endet nach dem Bedarfstermin | Warnung | Unterauftrag (Fertigung) |

Bedarfstermin = geplanter Start, sonst Starttermin, sonst Endtermin, sonst heute.

### Datenhinweise (fehlende Daten sind nie 0)

| Hinweis | Wann |
|---|---|
| unvollständig | kein Endtermin; Auftrag mit Arbeitsgängen nicht terminiert; Arbeitsgang ohne Arbeitsplatz; Kundenauftragsposition ohne Liefertermin; Unterauftrag ohne Endtermin; Bestellung ohne Liefertermin; Entwurf (Material/Kapazität erst nach Freigabe prüfbar) |
| veraltet | Terminierung älter als `VERALTET_TAGE`; Befunde aus Planrückstand und überfälligen Bestellungen |

Fehlt ein freier Lagerbestand ganz, lautet der Text „kein freier Lagerbestand gebucht“ (nicht „frei 0“), der
Datenstand bleibt leer.

## 4. Standardwerte

Alle Werte sind per Django-Setting `ERP_ENGPASSRADAR_<NAME>` (z. B. in `config/settings.py`) überschreibbar; es gibt
keine neuen `.env`-Variablen. Ohne Eintrag gelten:

| Name | Standard | Bedeutung |
|---|---|---|
| `HORIZONT_TAGE` | 14 | Standardzeitraum ab heute |
| `MAX_ZEITRAUM_TAGE` | 90 | längster wählbarer Zeitraum |
| `PUFFER_TAGE` | 2 | Mindestpuffer zum (Kunden-)Termin, darunter Warnung |
| `FREIGABE_VORLAUF_TAGE` | 3 | Entwurf mit Start innerhalb dieser Tage = kritisch |
| `VERALTET_TAGE` | 7 | Terminierung älter = Planstand veraltet |
| `CACHE_SEKUNDEN` | 120 | Ergebnis-Cache (0 = immer neu berechnen) |
| `MAX_AUFTRAEGE` | 500 | höchstens so viele Aufträge je Auswertung |
| `MAX_BEFUNDE_JE_ART` | 5 | Befunde je Auftrag und Ursachenart, Rest als „weitere“ |

## 5. Performance und Cache

- Abfragen je Auswertung konstant (Aufträge, Arbeitsgänge, Belegungen, Kalender mit Betriebskalender und
  Ausfallzeiten, Störmeldungen, Material, Bestand, Bestellungen, Kundenaufträge, Änderungsanträge). Der Test
  `test_abfragen_konstant_bei_mehr_auftraegen` prüft gleiche Abfragezahl bei zusätzlichen Aufträgen,
  `test_ansicht_im_budget` ≤ `BUDGET_QUERIES_LISTE` (15) für die ganze Seite ohne Cache.
- Ergebnis-Cache über `apps.core.cache.kennzahl` (Präfix `erp:kz:`), Schlüssel aus Datum, Zeitraum, Linie und
  Auftragssuche. Ursache, Schwere und „nur meine“ filtern das gecachte Ergebnis. Die Seite zeigt den **Stand**;
  **Neu berechnen** (`?neu=1`) umgeht den Cache.
- `/engpassradar/` ist in `WEITERE_LISTEN` von `apps/core/tests_performance.py` und im Mobil-Check
  (`tests_ui/mobil_check.py`) enthalten.

## 6. Rechte, Menü, Datenschutz

- Rechte-Modul `engpassradar` (nur Aktion **lesen**), Menüeintrag per `erp_modul` in `apps.py` (Reihenfolge 30).
- Standardprofile (`apps/core/profile.py`): lesen für Sachbearbeiter Einkauf, Vertrieb, Produktion,
  Fertigungsleitung, Arbeitsvorbereitung; Administrator, Leitung und Nur Lesen über ihre Sammelrechte.
- Verweise auf Datenquellen erscheinen nur bei Leserecht im Zielmodul (sonst Text ohne Link).
- **Keine Personenauswertung:** Ersteller, Freigebende und Vertriebszuständige werden nur als interne IDs für den
  Filter „Nur meine Aufträge“ mitgeführt, nie angezeigt oder gezählt. Störmeldungen ohne Melder. Kennzahlen
  (Badges) zählen Aufträge, keine Personen.

## 7. Eine neue Regel ergänzen

1. Funktion `_regel_<name>(zeilen, …)` in `services.py`: Daten **gebündelt** für `list(zeilen)` laden (keine Abfrage
   je Auftrag), Befunde mit `zeile.befund(art, schwere, text, quelle, links, datenstand, veraltet=…)` und
   Datenhinweise mit `zeile.hinweis(UNVOLLSTAENDIG|VERALTET, text)` setzen. Verweise mit
   `_link(text, url_name, *args, modul=…, query=…)` – `modul` steuert die Rechteprüfung.
2. In `auswerten()` aufrufen; neue Ursachenart ggf. in `URSACHEN`/`URSACHE_ICONS` ergänzen.
3. Kennzahlen nur aus der Kennzahlenbibliothek (`apps/kennzahlen`) oder einer hier dokumentierten Datenquelle;
   fehlende Daten als Datenhinweis, nie als 0.
4. Tests in `apps/engpassradar/tests.py` (Text, Quelle, Verweis, Schwere) und das Abfragebudget prüfen.

## 8. Tests

`python manage.py test apps.engpassradar --noinput` – 30 Tests: je Ursachenart Befund mit Text, Quelle und Verweis;
Material ohne Bestand nicht als 0; rechtzeitige/überfällige/späte Bestellungen; Überlast und Ausfallzeit als
Ursache; Störmeldung; Kundentermin; Puffer; Planrückstand; Entwurf und Änderungsantrag; unvollständige und veraltete
Daten; Filter Zeitraum/Linie/Auftrag/Ursache/Schwere/nur meine; Formularprüfung; nur lesend (Service und Ansicht);
anonym/ohne Recht; Verweise nur mit Zielrecht; keine Personennamen; Cache und Neu berechnen; konstante
Abfragezahl und Budget; Begrenzung der Auftragszahl; Modul und Profile.

## 9. Bekannte Grenzen

- Tagesraster: Kapazität je Arbeitsplatz und Tag (wie Kapazitätsplanung), keine Uhrzeit- oder Reihenfolgeprüfung
  innerhalb eines Tages.
- Material ohne Reservierungen, Chargen-/Lagerortbindung und Sperrbestand; nur freier Bestand und offene
  Bestellungen (Typ Bestellung). Rahmenverträge, Bestellvorschläge und Disposition werden nicht berücksichtigt.
- Entwürfe: nur Freigabeprüfung (Material und Kapazität erst nach Übernahme von Stückliste/Arbeitsplan bei Freigabe).
- Verantwortlichkeit nur über Ersteller, Freigebende und Zuständige der verknüpften Kundenaufträge; kein eigenes
  Verantwortlichkeitsfeld am Fertigungsauftrag.
- Schichtübergabebuch (A3) und Prüfmittel werden nicht ausgewertet; Störmeldungen ohne Detailseite (Verweis auf die
  Liste).
- Ergebnis bis zu 120 s alt (Stand angezeigt, „Neu berechnen“); höchstens 500 Aufträge je Auswertung.
- Keine Benachrichtigung, kein Export, keine REST-API.
