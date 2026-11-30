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
| Query-Budget-Tests | `assertNumQueries`-Tests: Query-Anzahl konstant bei 10 und 120 Datensätzen | `python manage.py test apps.core.tests_performance` |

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
