"""Audit-Schutz auf Datenbankebene (PostgreSQL): Das RMA-Protokoll ist eine reine Anfügetabelle (GoBD)."""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION rma_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'GoBD: % ist unveränderbar (nur Anfügen erlaubt)', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS rma_protokoll_unveraenderlich ON rma_rueckgabeprotokoll;
CREATE TRIGGER rma_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON rma_rueckgabeprotokoll
  FOR EACH ROW EXECUTE FUNCTION rma_unveraenderlich();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS rma_protokoll_unveraenderlich ON rma_rueckgabeprotokoll;
DROP FUNCTION IF EXISTS rma_unveraenderlich();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("rma", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
