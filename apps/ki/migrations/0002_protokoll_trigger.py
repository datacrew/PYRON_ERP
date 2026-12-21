"""Unveränderliches KI-Übermittlungsprotokoll auf Datenbankebene (PostgreSQL), P6 B1.

``ki_protokoll_unveraenderlich``: Protokolleinträge können nur angelegt, weder geändert noch gelöscht werden
(auch nicht über SQL oder das Django-Admin). Geprüft von ``manage.py erp_pruefen``.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION ki_protokoll_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'KI-Übermittlungsprotokoll ist unveränderlich (% verboten)', TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS ki_protokoll_unveraenderlich ON ki_kiprotokoll;
CREATE TRIGGER ki_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON ki_kiprotokoll
  FOR EACH ROW EXECUTE FUNCTION ki_protokoll_unveraenderlich();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS ki_protokoll_unveraenderlich ON ki_kiprotokoll;
DROP FUNCTION IF EXISTS ki_protokoll_unveraenderlich();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("ki", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
