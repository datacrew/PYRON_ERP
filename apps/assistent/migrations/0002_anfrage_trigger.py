"""Unveränderliches Anfrageprotokoll des KI-Assistenten auf Datenbankebene (PostgreSQL), P6 B2.

``assistent_anfrage_unveraenderlich``: Einträge können nur angelegt, weder geändert noch gelöscht werden (auch nicht
über SQL oder das Django-Admin). Geprüft von ``manage.py erp_pruefen``.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION assistent_anfrage_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'Anfrageprotokoll des KI-Assistenten ist unveränderlich (% verboten)', TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS assistent_anfrage_unveraenderlich ON assistent_assistentanfrage;
CREATE TRIGGER assistent_anfrage_unveraenderlich BEFORE UPDATE OR DELETE ON assistent_assistentanfrage
  FOR EACH ROW EXECUTE FUNCTION assistent_anfrage_unveraenderlich();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS assistent_anfrage_unveraenderlich ON assistent_assistentanfrage;
DROP FUNCTION IF EXISTS assistent_anfrage_unveraenderlich();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("assistent", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
