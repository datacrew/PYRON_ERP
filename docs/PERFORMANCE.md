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

**Lastdaten nie auf Produktivsystemen erzeugen.** Der Befehl verweigert die Ausführung bei `DJANGO_DEBUG=0`.
Empfohlen ist eine eigene Datenbank, z. B.:

```bash
sudo -u postgres createdb -O erp erp_last
sudo -u postgres psql -d erp_last -c "CREATE EXTENSION IF NOT EXISTS pg_stat_statements;"
POSTGRES_DB=erp_last python manage.py migrate
POSTGRES_DB=erp_last python manage.py erp_grunddaten && POSTGRES_DB=erp_last python manage.py erp_demodaten
POSTGRES_DB=erp_last python manage.py erzeuge_lastdaten            # ca. 4–5 Minuten
POSTGRES_DB=erp_last python manage.py erp_pg_statistik --zuruecksetzen
POSTGRES_DB=erp_last python manage.py erp_performance_messen --wiederholungen 15
POSTGRES_DB=erp_last python manage.py erp_pg_statistik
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

Kennzahlen werden je Modul-Block für alle Benutzer gemeinsam abgelegt; welche Blöcke ein Benutzer sieht,
entscheidet weiterhin seine (aktuelle) Berechtigung. Startseite und Cockpit zeigen „Kennzahlen Stand hh:mm Uhr“.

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
