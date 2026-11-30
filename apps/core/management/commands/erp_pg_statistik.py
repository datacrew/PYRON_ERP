"""Top-Queries aus pg_stat_statements (nach Gesamtzeit) – Grundlage für Index-Entscheidungen.

Voraussetzungen (einmalig, als PostgreSQL-Superuser – siehe deploy/INSTALLATION.md):
    postgresql.conf: shared_preload_libraries = 'pg_stat_statements'   (Neustart erforderlich)
    psql -d erp -c "CREATE EXTENSION IF NOT EXISTS pg_stat_statements;"
    psql -c "GRANT pg_read_all_stats TO erp;"     (damit der ERP-Benutzer alle Query-Texte sieht)

Beispiele:
    python manage.py erp_pg_statistik                 # Top 20 nach Gesamtzeit
    python manage.py erp_pg_statistik --zuruecksetzen # Statistik leeren (vor einer Messreihe)
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.utils import DatabaseError

SQL_TOP = """
SELECT calls, round(total_exec_time::numeric, 1), round(mean_exec_time::numeric, 2), rows,
       round((100 * shared_blks_hit / NULLIF(shared_blks_hit + shared_blks_read, 0))::numeric, 1), query
FROM pg_stat_statements
WHERE dbid = (SELECT oid FROM pg_database WHERE datname = current_database())
  AND query NOT ILIKE '%%pg_stat_statements%%'
ORDER BY total_exec_time DESC
LIMIT %s
"""


def verfuegbar():
    """True, wenn pg_stat_statements in dieser Datenbank installiert und geladen ist."""
    if connection.vendor != "postgresql":
        return False
    with connection.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements'")
        if not cur.fetchone():
            return False
        try:
            with connection.cursor() as c2:
                c2.execute("SELECT 1 FROM pg_stat_statements LIMIT 1")
        except DatabaseError:  # Extension angelegt, aber nicht in shared_preload_libraries geladen
            return False
    return True


class Command(BaseCommand):
    help = "Zeigt die teuersten SQL-Anweisungen aus pg_stat_statements (Top-N nach Gesamtzeit)."

    def add_arguments(self, parser):
        parser.add_argument("--anzahl", type=int, default=20)
        parser.add_argument("--zuruecksetzen", action="store_true", help="Statistik zurücksetzen")
        parser.add_argument("--laenge", type=int, default=160, help="Maximale Länge des Query-Texts")

    def handle(self, *args, anzahl, zuruecksetzen, laenge, **opts):
        if not verfuegbar():
            raise CommandError(
                "pg_stat_statements ist nicht verfügbar. Bitte in postgresql.conf "
                "„shared_preload_libraries = 'pg_stat_statements'“ setzen, PostgreSQL neu starten und als Superuser "
                "„CREATE EXTENSION pg_stat_statements;“ in der ERP-Datenbank ausführen (siehe INSTALLATION.md).")
        with connection.cursor() as cur:
            if zuruecksetzen:
                try:
                    cur.execute("SELECT pg_stat_statements_reset()")
                except DatabaseError as exc:
                    raise CommandError(f"Zurücksetzen nicht erlaubt (Superuser bzw. GRANT EXECUTE nötig): {exc}")
                self.stdout.write(self.style.SUCCESS("pg_stat_statements zurückgesetzt."))
                return
            cur.execute(SQL_TOP, [anzahl])
            zeilen = cur.fetchall()
        self.stdout.write("| # | Aufrufe | Gesamt (ms) | Ø (ms) | Zeilen | Cache-Treffer % | Query |")
        self.stdout.write("|---:|---:|---:|---:|---:|---:|---|")
        for i, (calls, gesamt, mittel, rows, hit, query) in enumerate(zeilen, start=1):
            text = " ".join(query.split())
            text = (text[:laenge] + " …") if len(text) > laenge else text
            text = text.replace("|", "\\|")
            self.stdout.write(f"| {i} | {calls} | {gesamt} | {mittel} | {rows} | {hit if hit is not None else '–'} | "
                              f"`{text}` |")
