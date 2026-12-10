"""Audit-Schutz auf Datenbankebene (PostgreSQL): das Druckprotokoll ist eine reine Anfügetabelle."""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION druck_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'GoBD: % ist unveränderbar (nur Anfügen erlaubt)', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS druck_protokoll_unveraenderlich ON druck_druckprotokoll;
CREATE TRIGGER druck_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON druck_druckprotokoll
  FOR EACH ROW EXECUTE FUNCTION druck_unveraenderlich();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS druck_protokoll_unveraenderlich ON druck_druckprotokoll;
DROP FUNCTION IF EXISTS druck_unveraenderlich();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("druck", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
