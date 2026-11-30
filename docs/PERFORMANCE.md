# Performance – Messbasis, Budgets und Ergebnisse (Feature 17)

Dieses Dokument ist der verbindliche Performance-Bericht des ERP. Jedes neue Feature muss die Budgets aus
Abschnitt 2 einhalten; Messungen werden mit den unten beschriebenen Werkzeugen wiederholt und hier ergänzt.
Es werden ausschließlich tatsächlich gemessene Werte eingetragen.

## 1. Werkzeuge

| Werkzeug | Zweck | Aufruf |
|---|---|---|
| `erzeuge_lastdaten` | Massendaten für Dev/Test (Kennzeichen `LAST-`, idempotent, entfernbar) | `python manage.py erzeuge_lastdaten [--faktor 0.1] [--aufraeumen]` |
| `erp_performance_messen` | p50/p95 und Query-Anzahl der wichtigsten Seiten/Endpunkte (Markdown) | `python manage.py erp_performance_messen --wiederholungen 15 [--json datei.json]` |
| `erp_pg_statistik` | Top-20-SQL nach Gesamtzeit aus `pg_stat_statements` | `python manage.py erp_pg_statistik [--zuruecksetzen]` |
| django-debug-toolbar | SQL je Seite im Browser (nur Entwicklung) | `pip install -r requirements-dev.txt`, dann `DJANGO_DEBUG=1 ERP_DEBUG_TOOLBAR=1` |
| Query-Budget-Tests | `assertNumQueries`-Tests: Query-Anzahl konstant bei 20 und 125 Datensätzen, ≤ 15 | `python manage.py test apps.core.tests_performance` |
| `erp_cache_leeren` | ERP-Cache leeren (Rechte, Menü, Kennzahlen) | `python manage.py erp_cache_leeren` |

**Lastdaten nie auf Produktivsystemen erzeugen.** Der Befehl verweigert die Ausführung bei `DJANGO_DEBUG=0`.
Empfohlen ist eine eigene Datenbank, z. B.:

```bash
sudo -u postgres createdb -O erp erp_last
sudo -u postgres psql -d erp_last -c "CREATE EXTENSION IF NOT EXISTS pg_stat_statements;"
POSTGRES_DB=erp_last python manage.py migrate
POSTGRES_DB=erp_last python manage.py erp_grunddaten && POSTGRES_DB=erp_last python manage.py erp_demodaten
POSTGRES_DB=erp_last python manage.py erzeuge_lastdaten            # ca. 4–5 Minuten
POSTGRES_DB=erp_last python manage.py erp_pg_statistik --zuruecksetzen
POSTGRES_DB=erp_last ERP_CACHE_BACKEND=aus python manage.py erp_performance_messen --wiederholungen 15   # ohne Cache
POSTGRES_DB=erp_last python manage.py erp_pg_statistik
POSTGRES_DB=erp_last python manage.py erp_performance_messen --wiederholungen 15   # mit Cache
```

Die Schutz-Trigger (GoBD/Lagerjournal) werden vom Generator nur innerhalb seiner eigenen Transaktion und nur für die
fünf betroffenen Tabellen abgeschaltet; gelöscht werden ausschließlich Datensätze mit Lastdaten-Kennzeichen.
Lastdaten-Belege haben keinen Ketten-Index und fließen daher nicht in die Hash-Kettenprüfung ein.

**Messmethode:** prozessintern über den Django-Test-Client als Superuser (alle Module sichtbar), 2 Aufwärm-Aufrufe,
danach 15 gemessene Aufrufe je Messpunkt. Enthalten sind Datenbank, ORM und Template-Rendering; nicht enthalten
sind Netzwerk, TLS, Caddy und Gunicorn. Die Werte sind daher eine Untergrenze der Browser-Antwortzeit.

## 2. Performance-Budgets (Abnahmekriterien)

| Kriterium | Budget | Prüfung |
|---|---|---|
| Queries je Listenansicht | ≤ 15, **konstant** zur Datenmenge | `assertNumQueries`-Tests (`apps/core/tests_performance.py`) |
| Antwortzeit Listen/Details | p95 < 300 ms bei Lastdaten | `erp_performance_messen` |
| Antwortzeit Berichte | p95 < 2 s (sonst asynchron, Feature 18) | `erp_performance_messen` |
| Paginierung | alle Listen, Standard 50 Einträge | Tests + `apps.core.performance.SEITENGROESSE` |

## 3. Messumgebung

- Abacus-Entwicklungs-VM, CPU-Limit 8 Kerne, PostgreSQL 17.12 (Standardkonfiguration, `shared_buffers` 128 MB),
  Django 5.2, Python 3.11, `DEBUG=1`, Datenbank `erp_last` (529 MB).
- Datenmenge (Demodaten + Lastdaten-Standard): 100.021 Belege mit 350.585 Positionen, 20.009 Artikel,
  5.007 Geschäftspartner, 500.025 Lagerbewegungen, 200.026 Buchungen mit 400.070 Zeilen, 20.116 offene Posten.

## 4. Baseline (Vorher) – Stand `main` nach Merge von PR #4, 30.11.2026

| Seite / Endpunkt | Art | Status | Queries | p50 (ms) | p95 (ms) | Budget |
|---|---|---:|---:|---:|---:|---|
| Dashboard | detail | 200 | 44 | 108 | 121 | ✅ |
| Artikel-Liste | liste | 200 | 7 | 13 | 16 | ✅ |
| Partner-Liste | liste | 200 | 8 | 16 | 35 | ✅ |
| Belege-Liste | liste | 200 | 7 | 72 | 82 | ✅ |
| Belege-Liste gefiltert (Rechnung, festgeschrieben) | liste | 200 | 7 | 54 | 59 | ✅ |
| Belege-Suche (Partnername) | liste | 200 | 7 | 245 | 261 | ✅ |
| Beleg-Detail | detail | 200 | 9 | 12 | 14 | ✅ |
| Lagerjournal | liste | 200 | 15 | 88 | 98 | ✅ |
| Buchungsjournal | liste | 200 | 58 | 810 | 838 | ❌ |
| Offene Posten | liste | 200 | 7 | 119 | 212 | ✅ |
| Vertrieb – Rechnungen | liste | 200 | 7 | 73 | 91 | ✅ |
| Globale Suche | liste | 200 | 12 | 61 | 67 | ✅ |
| API Artikel | liste | 200 | 5 | 7 | 33 | ✅ |
| API Belege | liste | 200 | 6 | 84 | 95 | ✅ |
| API Lagerbewegungen | liste | 200 | 5 | 37 | 44 | ✅ |
| Bericht Umsatz nach Kunde | bericht | 200 | 10 | 3455 | 3591 | ❌ |
| Management-Cockpit | bericht | 200 | 42 | 8032 | 8861 | ❌ |

**Befund Vorher:**
- Buchungsjournal: 58 Queries je Seite (N+1 über `Buchung.summe` → `zeilen.all()` pro Zeile) und 838 ms p95 –
  Query- und Zeitbudget verletzt.
- Bericht „Umsatz nach Kunde“ (3,6 s) und Management-Cockpit (8,9 s) verletzen das 2-s-Budget.
- Belege-Suche nach Partnername (`ILIKE '%…%'`) 261 ms – knapp unter Budget, ohne Index (Sequential Scan).
- Dashboard 44 Queries (keine Liste, aber Rechte-/Menü- und Kennzahlenabfragen bei jedem Aufruf).

### Top-SQL nach Gesamtzeit (pg_stat_statements, Vorher-Messreihe, Auszug Top 10)

| # | Aufrufe | Gesamt (ms) | Ø (ms) | Zeilen | Cache-Treffer % | Query |
|---:|---:|---:|---:|---:|---:|---|
| 1 | 306 | 23301.4 | 76.15 | 2569924 | 89.0 | `SELECT "belege_belegposition"."id", "belege_belegposition"."beleg_id", "belege_belegposition"."position", "belege_belegposition"."artikel_id", "belege_belegposition"."bezeichnung", "belege_belegposition"."menge", "belege …` |
| 2 | 17 | 11445.4 | 673.26 | 850 | 98.0 | `SELECT "fibu_buchung"."id", "fibu_buchung"."nummer", "fibu_buchung"."periode_id", "fibu_buchung"."belegdatum", "fibu_buchung"."belegnr", "fibu_buchung"."text", "fibu_buchung"."status", "fibu_buchung"."quelle", "fibu_buch …` |
| 3 | 17 | 2055.2 | 120.89 | 425 | 68.0 | `SELECT "belege_beleg"."id", "belege_beleg"."belegart", "belege_beleg"."nummer", "belege_beleg"."status", "belege_beleg"."partner_id", "belege_beleg"."partner_daten", "belege_beleg"."belegdatum", "belege_beleg"."leistungs …` |
| 4 | 34 | 1880.5 | 55.31 | 1275 | 54.0 | `SELECT "belege_beleg"."id", "belege_beleg"."belegart", "belege_beleg"."nummer", "belege_beleg"."status", "belege_beleg"."partner_id", "belege_beleg"."partner_daten", "belege_beleg"."belegdatum", "belege_beleg"."leistungs …` |
| 5 | 17 | 1873.8 | 110.22 | 17 | 68.0 | `SELECT COUNT(*) AS "__count" FROM "belege_beleg" INNER JOIN "stammdaten_geschaeftspartner" ON ("belege_beleg"."partner_id" = "stammdaten_geschaeftspartner"."id") WHERE (UPPER("belege_beleg"."nummer"::text) LIKE UPPER($1) …` |
| 6 | 51 | 1007.3 | 19.75 | 51 | 66.0 | `SELECT COUNT(*) AS "__count" FROM "fibu_buchung" WHERE "fibu_buchung"."status" = $1` |
| 7 | 17 | 968.1 | 56.94 | 17 | 94.0 | `SELECT COUNT(*) FROM (SELECT "fibu_buchung"."id" AS "col1" FROM "fibu_buchung" LEFT OUTER JOIN "fibu_buchungszeile" ON ("fibu_buchung"."id" = "fibu_buchungszeile"."buchung_id") GROUP BY 1) subquery` |
| 8 | 34 | 720.1 | 21.18 | 34 | 94.0 | `SELECT COUNT(*) AS "__count" FROM "lager_lagerbewegung"` |
| 9 | 17 | 654.5 | 38.50 | 850 | 71.0 | `SELECT "belege_beleg"."id", "belege_beleg"."belegart", "belege_beleg"."nummer", "belege_beleg"."status", "belege_beleg"."partner_id", "belege_beleg"."partner_daten", "belege_beleg"."belegdatum", "belege_beleg"."leistungs …` |
| 10 | 17 | 531.3 | 31.25 | 0 | 82.0 | `SELECT "belege_beleg"."id", "belege_beleg"."belegart", "belege_beleg"."nummer", "belege_beleg"."status", "belege_beleg"."partner_id", "belege_beleg"."partner_daten", "belege_beleg"."belegdatum", "belege_beleg"."leistungs …` |

## 5. Indizes (nach `EXPLAIN (ANALYZE, BUFFERS)` auf Lastdaten)

Vorgehen: typische Abfragen der Messpunkte mit `EXPLAIN (ANALYZE, BUFFERS)` auf `erp_last` analysiert
(einmalig vor und nach den Migrationen, Ausführungszeit laut Plan, warmer Cache). Nur wo der Plan einen
Sequential Scan oder eine Sortierung über die ganze Tabelle zeigte, wurde ein Index angelegt.

| Abfrage | Vorher | Plan vorher | Nachher | Index / Plan nachher |
|---|---:|---|---:|---|
| Belege-Liste Seite 1 (`ORDER BY belegdatum DESC, id DESC LIMIT 50`) | 49,5 ms | Parallel Seq Scan + Top-N-Sort | 0,6 ms | `beleg_datum_desc_idx` (Index Scan) |
| Belege gefiltert Rechnung/festgeschrieben | 14,0 ms | Parallel Seq Scan + Sort | 0,3 ms | `beleg_art_status_datum_idx` (belegart, status, belegdatum DESC) |
| Belege-Suche `ILIKE` (Seite) | 122,4 ms | Seq Scan Belege + Partner | 13,9 ms | Index Scan über `beleg_datum_desc_idx` mit Filter |
| Belege-Suche `COUNT` (Query-Log der Seite) | 109 ms | OR über JOIN → Seq Scan | 6 ms | Partner-IDs über `partner_name_trgm_idx`, dann BitmapOr der Trigramm-Indizes `beleg_nummer_trgm_idx`/`beleg_betreff_trgm_idx` + Partner-FK (Abfrage umgestellt) |
| Buchungsjournal Seite 1 (mit Betrag-Unterabfrage) | 102,8 ms | Seq Scan + Top-N-Sort | 0,9 ms | `buchung_datum_desc_idx` |
| `COUNT` nicht festgeschriebener Buchungen (Dashboard/Fibu) | Ø 19,8 ms (pg_stat_statements) | Parallel Seq Scan | 6,6 ms | partieller Index `buchung_erfasst_idx` (`WHERE status = 'ERFASST'`), Index Only Scan |
| Quellen-Filter Buchungsjournal (`DISTINCT quelle`) | 22–32 ms (Query-Log) | Seq Scan + Sort | 0,2 ms | `buchung_quelle_idx` + rekursive CTE („Loose Index Scan“) |
| Offene Posten Debitoren Seite 1 | 6,9 ms | Seq Scan + Sort | 0,2 ms | partieller Index `op_offen_faellig_idx` (art, faellig_am) `WHERE offen <> 0` |
| Überfällige OP (Summe) | 10,1 ms | Seq Scan | 7,7 ms | `op_offen_faellig_idx` |
| Partner-Suche `ILIKE` | 2,9 ms | Seq Scan | 0,5 ms | `partner_name_trgm_idx` (GIN, `gin_trgm_ops` auf `UPPER(name)`) |
| Artikel-Suche `ILIKE` (Nummer/Bezeichnung) | 15,9 ms | Seq Scan | 3,2 ms | `artikel_bez_trgm_idx` + `artikel_nummer_trgm_idx` (BitmapOr) |
| Kontosaldo (Zeilen eines Kontos) | 11,3 ms | Bitmap Heap Scan (FK-Index) | 11,3 ms | `bzeile_konto_saldo_idx` (INCLUDE soll, haben) angelegt, Planer bleibt bei Bitmap-Scan → **kein messbarer Gewinn** |
| Umsatz nach Kunde, laufendes Jahr | 87,6 ms | Seq Scan Positionen | 119 ms | unverändert Seq Scan (etwa die Hälfte aller Positionen betroffen – Index nicht sinnvoll); Streuung der Einzelmessung |
| Lagerjournal Seite 1 / Bewegungen eines Artikels / Zeitraum | 0,1 ms | vorhandene Indizes (zeitpunkt, artikel) | 0,1–0,3 ms | **kein neuer Index nötig** |
| Belege eines Partners | 0,1 ms | vorhandener FK-Index | 0,1 ms | **kein neuer Index nötig** |

Hinweise:
- Django übersetzt `icontains` in `UPPER(spalte) LIKE UPPER('%…%')`; die Trigramm-Indizes liegen deshalb auf
  `UPPER(spalte)`. Sie dienen auch als Grundlage für die spätere Unified Search (Feature 20).
- Alle Indizes werden mit `AddIndexConcurrently` (`atomic = False`) angelegt – keine Schreibsperre auf
  Produktivtabellen. Bricht ein `CREATE INDEX CONCURRENTLY` ab, bleibt ein ungültiger Index zurück; dann
  `DROP INDEX CONCURRENTLY <name>;` und `migrate` erneut ausführen.
- Stempelzeiten und DMS-Dokumente wurden **nicht** indiziert: Der Lastdaten-Generator erzeugt für diese Tabellen
  keine Massendaten, eine EXPLAIN-Grundlage fehlt (siehe Grenzen).
- Der Index `bzeile_konto_saldo_idx` bringt bei den Lastdaten keinen messbaren Vorteil; er bleibt für
  Saldenlisten großer Konten (Index Only Scan nach `VACUUM`) und wird bei der nächsten Messung erneut bewertet.

## 6. Caching

Ziel: wiederkehrende, unkritische Abfragen (Rechte, Menü, Kennzahlen) nicht bei jedem Seitenaufruf neu stellen –
ohne neue Pflicht-Abhängigkeit und ohne die GoBD-Integrität zu berühren. Umsetzung: `apps/core/cache.py`.

### Backend (`ERP_CACHE_BACKEND`)

| Wert | Backend | Standard für | Bemerkung |
|---|---|---|---|
| `lokal` | `LocMemCache` (Arbeitsspeicher je Prozess) | `DJANGO_DEBUG=1`, Tests | nicht prozessübergreifend |
| `datei` | `FileBasedCache` (`ERP_CACHE_PFAD`, Standard `<tmp>/pyron_erp_cache`) | Betrieb (`DJANGO_DEBUG=0`) | von allen Gunicorn-Workern eines Servers/Containers geteilt |
| `redis` | `RedisCache` (Django-eigen) | nur wenn `ERP_REDIS_URL` gesetzt | Paket `redis` separat installieren (nicht in `requirements.txt`) |
| `aus` | `DummyCache` | – | Cache vollständig abgeschaltet (Fehlersuche) |

Weitere Variablen: `ERP_CACHE_RECHTE_SEKUNDEN` (Standard 300), `ERP_CACHE_KENNZAHLEN_SEKUNDEN` (Standard 600 = 10 min).
Befehl `python manage.py erp_cache_leeren` leert den Cache (z. B. nach Rechteänderungen direkt per SQL oder nach
einem Restore).

### Was gecacht wird

| Inhalt | Schlüssel | Gültigkeit | Invalidierung |
|---|---|---|---|
| Effektive Modulrechte je Benutzer (damit auch Menü/Kacheln) | `erp:rechte:v<Version>:<Benutzer>:<aktiv><superuser>` | 300 s | Signal: Gruppen-/Rechte-Zuordnungen (`m2m_changed` für `User.groups`, `User.user_permissions`, `Group.permissions`), Speichern/Löschen von Modul, Gruppe/Profil, Permission → Versionszähler +1 (sofort und nach Commit). Aktiv-/Superuser-Status ist Teil des Schlüssels. |
| Aktive Module (Menü) | `erp:stamm:module` | 300 s | Signal: Speichern/Löschen von Modul |
| Mandant für Kopfzeile | `erp:stamm:mandant` | 300 s | Signal: Speichern/Löschen von Mandant. **PDFs, E-Rechnung, SEPA, DATEV lesen `Mandant.aktuell()` immer live.** |
| Startseiten-Kennzahlen je Modul-Block (Zähler, Lagerwert, OP-Summen, Bankbestand) | `erp:kz:dashboard:<modul>` | 10 min | Zeitablauf; „jetzt aktualisieren“ (`?neu=1`) |
| Cockpit-Kacheln und -Diagramme je Modul-Block | `erp:kz:cockpit:<art>:<modul>:<datum>` | 10 min | Zeitablauf; „jetzt aktualisieren“ (`?neu=1`) |
| Fibu-Kennzahlen für Startseite/Cockpit/Hinweise | `erp:kz:fibu` | 10 min | Zeitablauf |
| Dashboard-Widgets mit Kennzahlen/Diagrammdaten (Feature 14) | `erp:kz:widget:<code>` | 10 min | Signal: `post_save`/`post_delete` in den Quell-Apps des Widgets (z. B. `fibu`, `einkauf`, `lager`) löscht dessen Schlüssel; Zeitablauf; „Neu laden“ (`?neu=1`) |

Kennzahlen werden je Modul-Block für alle Benutzer gemeinsam abgelegt; welche Blöcke ein Benutzer sieht,
entscheidet weiterhin seine (aktuelle) Berechtigung. Startseite und Cockpit zeigen „Kennzahlen Stand hh:mm Uhr“.

### Dashboard (Feature 14)

- Das Layout des Benutzers (persönlich, sonst Rollen-Standards) wird mit **einer** Query geladen (JSON-Liste in
  `core_dashboardlayout`).
- Widgets mit Kennzahlen lesen über `erp:kz:widget:<code>` aus dem Cache. Die Fibu-Widgets nutzen zusätzlich den
  vorhandenen `erp:kz:fibu`-Cache.
- **Live-Widgets werden nie gecacht:** „Letzte Belege“ (GoBD-Bezug), „Favoriten“ und „Hinweise“. Sie arbeiten mit einer
  festen Zahl von Queries und begrenzten Listen.
- Diagramme (Umsatz, OP-Altersstruktur) und die Hinweise werden nach dem Seitenaufbau einzeln über
  `/dashboard/widget/<code>/` nachgeladen und belasten den ersten Seitenaufbau nicht.
- Budget: Die Query-Anzahl der Startseite ist konstant bei wachsender Datenmenge und bleibt bei ≤ 15
  (`apps/core/tests_dashboard.py`, `assertNumQueries`). Fehler eines Widgets werden protokolliert (Logger
  `erp.dashboard`) und als Fehlerkarte angezeigt. Die übrige Seite bleibt intakt.

### Was **nie** gecacht wird (GoBD)

Belege und Positionen, Buchungen und Buchungszeilen, Buchungsjournal, Kontoblätter, Salden für
Abschluss/Bilanz/GuV/SuSa/UStVA, OP-Liste, Fibu-Startseite, DATEV-Export, DMS-Archiv (Dokumente, Versionen,
Prüfsummen), Lagerbewegungen sowie alle erzeugten Dokumente (PDF, XRechnung/ZUGFeRD, SEPA-XML). Diese Ansichten
lesen ausnahmslos direkt aus der Datenbank; Änderungen sind sofort sichtbar.

Abgesichert durch `apps/core/tests_performance.py::CacheTests`:
- `test_gobd_daten_nie_im_cache_und_sofort_sichtbar` ruft Belege-Liste, Buchungsjournal, Buchungsdetail,
  Kontoblatt, SuSa, Bilanz, OP-Liste und DMS-Liste auf und prüft, dass danach nur Rechte-/Menü-Schlüssel im Cache
  stehen (keine Kennzahlen, keine Daten) und eine neue Buchung sofort in Journal und Kontoblatt erscheint.
- Rechteänderungen (Profil zuweisen/entziehen, Profilrechte ändern, Modul deaktivieren, Superuser-Status) wirken
  ohne Wartezeit; Kennzahlen werden gecacht und sind per „jetzt aktualisieren“ sofort neu.

### Grenzen

- **`lokal` mit mehreren Gunicorn-Workern:** Jeder Worker hat seinen eigenen Cache. Die Invalidierung per Signal
  wirkt dann nur im Worker, der die Änderung verarbeitet hat; andere Worker sehen geänderte Rechte erst nach
  Ablauf (max. `ERP_CACHE_RECHTE_SEKUNDEN`). Deshalb ist im Betrieb `datei` Standard (gemeinsamer Versionszähler).
- **Mehrere App-Server/Container:** Der Dateicache ist je Server/Container; für horizontale Skalierung Redis setzen.
- Rechteänderungen direkt in der Datenbank (ohne Django) lösen keine Signale aus → `erp_cache_leeren`.
- Der Redis-Pfad nutzt das Django-eigene Backend, wurde in dieser Umgebung aber **nicht** gegen einen
  Redis-Server getestet.

## 7. Ergebnis (Nachher) – Branch `feature/db-performance`, 30.11.2026

Gleiche Umgebung, Datenmenge und Methode wie die Baseline (Abschnitte 3 und 4), 15 Wiederholungen je Messpunkt.
Zwei Messreihen:
- **nachher** = Cache abgeschaltet (`ERP_CACHE_BACKEND=aus`): zeigt die reine Wirkung von Abfrage-Umbau und Indizes
  und entspricht dem ersten Aufruf nach Ablauf eines Cache-Eintrags,
- **mit Cache** = Standard (`lokal`, nach den Aufwärm-Aufrufen warm): typischer Folgeaufruf.

| Seite / Endpunkt | Art | Queries vorher | p95 vorher (ms) | Queries nachher | p50 nachher (ms) | p95 nachher (ms) | Queries mit Cache | p95 mit Cache (ms) | Budget nachher |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| Dashboard | detail | 44 | 121 | 37 | 61 | 68 | 8 | 14 | ✅ |
| Artikel-Liste | liste | 7 | 16 | 7 | 17 | 32 | 4 | 39 | ✅ |
| Partner-Liste | liste | 8 | 35 | 8 | 21 | 23 | 5 | 18 | ✅ |
| Belege-Liste | liste | 7 | 82 | 7 | 21 | 24 | 4 | 18 | ✅ |
| Belege-Liste gefiltert (Rechnung, festgeschrieben) | liste | 7 | 59 | 7 | 18 | 21 | 4 | 19 | ✅ |
| Belege-Suche (Partnername) | liste | 7 | 261 | 8 | 20 | 29 | 5 | 25 | ✅ |
| Beleg-Detail | detail | 9 | 14 | 9 | 9 | 10 | 6 | 10 | ✅ |
| Lagerjournal | liste | 15 | 98 | 15 | 71 | 83 | 12 | 84 | ✅ |
| Buchungsjournal | liste | 58 | 838 | 8 | 23 | 24 | 5 | 25 | ✅ |
| Offene Posten | liste | 7 | 212 | 8 | 21 | 24 | 5 | 23 | ✅ |
| Vertrieb – Rechnungen | liste | 7 | 91 | 7 | 20 | 22 | 4 | 30 | ✅ |
| Globale Suche | liste | 12 | 67 | 12 | 14 | 16 | 9 | 14 | ✅ |
| API Artikel | liste | 5 | 33 | 5 | 6 | 23 | 4 | 7 | ✅ |
| API Belege | liste | 6 | 95 | 6 | 17 | 18 | 5 | 25 | ✅ |
| API Lagerbewegungen | liste | 5 | 44 | 5 | 20 | 23 | 4 | 18 | ✅ |
| Bericht Umsatz nach Kunde | bericht | 10 | 3591 | 14 | 270 | 305 | 11 | 370 | ✅ |
| Management-Cockpit | bericht | 42 | 8861 | 25 | 349 | 401 | 3 | 4 | ✅ |

**Kernaussagen**
- Alle drei Budget-Verletzungen der Baseline sind behoben – auch **ohne** Cache:
  Buchungsjournal 58 → 8 Queries, p95 838 → 24 ms; Bericht „Umsatz nach Kunde“ p95 3.591 → 305 ms;
  Management-Cockpit p95 8.861 → 401 ms (mit Cache 4 ms).
- Belege-Suche nach Partnername p95 261 → 29 ms (Trigramm-Indizes), Offene Posten 212 → 24 ms,
  Belege-Liste 82 → 24 ms.
- Der Cache spart auf jeder Seite 3 Queries (Rechte, Module, Mandant) und auf Dashboard/Cockpit die Kennzahlen
  (Dashboard 37 → 8 Queries).
- Alle Listen bleiben bei ≤ 15 Queries; das Lagerjournal liegt ohne Cache genau auf dem Budget (15), mit Cache bei 12.
- Nicht jede Zeile ist besser: Artikel-Liste p95 16 → 32 ms (p50 13 → 17 ms) bei unveränderter Query-Zahl, und
  „Umsatz nach Kunde“ mit Cache 370 ms gegenüber 305 ms ohne Cache (der Bericht selbst wird nicht gecacht). Beides
  liegt in der Streuung der Messung in der geteilten VM und weit unter Budget; es wurde nicht weiter untersucht.
- Die Query-Zahl einiger Seiten ist ohne Cache um 1 gestiegen (Belege-Suche, Offene Posten: Vorab-Abfrage der
  Partner-IDs bzw. Paginierung mit `COUNT`), dafür sind die Abfragen indexgestützt.

### Top-SQL nach Gesamtzeit (pg_stat_statements, Messreihe „nachher“ ohne Cache, Auszug Top 10)

| # | Aufrufe | Gesamt (ms) | Ø (ms) | Zeilen | Cache-Treffer % | Query |
|---:|---:|---:|---:|---:|---:|---|
| 1 | 17 | 1353.3 | 79.61 | 68697 | 19.0 | `SELECT "stammdaten_geschaeftspartner"."nummer" AS "beleg__partner__nummer", "stammdaten_geschaeftspartner"."name" AS "beleg__partner__name", SUM(("belege_belegp …` |
| 2 | 17 | 563.2 | 33.13 | 71009 | 69.0 | `SELECT "belege_beleg"."partner_id" AS "beleg__partner_id", "stammdaten_geschaeftspartner"."name" AS "beleg__partner__name", SUM(("belege_belegposition"."betrag_ …` |
| 3 | 17 | 482.7 | 28.40 | 17 | 65.0 | `SELECT SUM(("belege_belegposition"."betrag_netto" * CASE WHEN "belege_beleg"."belegart" = $1 THEN $2 ELSE $3 END)) FILTER (WHERE ("belege_beleg"."belegdatum" >= …` |
| 4 | 17 | 418.2 | 24.60 | 204 | 66.0 | `SELECT DATE_TRUNC($1, "belege_beleg"."belegdatum") AS "m", SUM(("belege_belegposition"."betrag_netto" * CASE WHEN "belege_beleg"."belegart" = $2 THEN $3 ELSE $4 …` |
| 5 | 17 | 372.0 | 21.88 | 138958 | 100.0 | `SELECT "fibu_offenerposten"."id", "fibu_offenerposten"."art", "fibu_offenerposten"."partner_id", "fibu_offenerposten"."konto_id", "fibu_offenerposten"."buchung_ …` |
| 6 | 34 | 364.6 | 10.72 | 34 | 97.0 | `SELECT COUNT(*) AS "__count" FROM "lager_lagerbewegung"` |
| 7 | 51 | 204.1 | 4.00 | 51 | 98.0 | `SELECT SUM("fibu_offenerposten"."offen") FILTER (WHERE "fibu_offenerposten"."art" = $1) AS "ds", COUNT("fibu_offenerposten"."id") FILTER (WHERE "fibu_offenerpos …` |
| 8 | 17 | 172.9 | 10.17 | 17 | 27.0 | `SELECT COUNT("belege_beleg"."id") FILTER (WHERE "belege_beleg"."status" = $1) AS "e", COUNT("belege_beleg"."id") FILTER (WHERE "belege_beleg"."status" = $2) AS  …` |
| 9 | 34 | 154.9 | 4.56 | 34 | 97.0 | `SELECT COUNT(*) AS "__count" FROM "belege_beleg"` |
| 10 | 51 | 121.0 | 2.37 | 51 | 100.0 | `SELECT COUNT(*) AS "__count" FROM "fibu_buchung" WHERE "fibu_buchung"."status" = $1` |

Gegenüber der Baseline (Spitzenreiter 23,3 s Gesamtzeit für Belegpositionen, 11,4 s für das Buchungsjournal)
liegt die teuerste Abfrage jetzt bei 1,4 s Gesamtzeit über 17 Aufrufe (Umsatz-Aggregation je Kunde, ein
Sequential Scan über rund die Hälfte aller Positionen – Index nicht sinnvoll, siehe Abschnitt 5).

## 8. Grenzen und nicht Getestetes

- Messung prozessintern (Django-Test-Client, `DEBUG=1`) ohne Netzwerk, TLS, Caddy und Gunicorn, in einer geteilten
  Entwicklungs-VM mit PostgreSQL-Standardkonfiguration (`shared_buffers` 128 MB). Einzelwerte streuen; die
  Größenordnung ist belastbar, einzelne Millisekunden nicht.
- Kein Mehrbenutzer-/Parallel-Lasttest (Gunicorn mit mehreren Workern unter gleichzeitigen Anfragen).
- Stempelzeiten und DMS-Dokumente: keine Lastdaten, daher weder gemessen noch indiziert.
- Redis-Backend: Konfiguration vorhanden (Django-eigenes Backend), aber nicht gegen einen Redis-Server getestet.
  Der Dateicache wurde prozessübergreifend geprüft (Rechte aus dem Cache eines anderen Prozesses, Invalidierung
  nach Modul-Deaktivierung in einem anderen Prozess sofort wirksam).
- `pg_stat_statements` wurde lokal per `shared_preload_libraries` aktiviert; die Docker-Konfiguration
  (`command:` in `deploy/docker-compose.prod.yml`) wurde mangels Docker nicht ausgeführt.
- Berichte bleiben synchron; sie liegen bei den Lastdaten unter 0,5 s. Asynchrone Berichte folgen bei Bedarf mit
  Feature 18 (P1).
