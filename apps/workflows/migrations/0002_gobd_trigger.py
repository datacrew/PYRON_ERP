"""Audit-Schutz auf Datenbankebene (PostgreSQL), zusätzlich zum Schutz im Modell: das Workflow-Protokoll ist eine
reine Anfügetabelle (UPDATE/DELETE werden abgewiesen)."""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION workflows_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'GoBD: % ist unveränderbar (nur Anfügen erlaubt)', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS workflows_protokoll_unveraenderlich ON workflows_workflowprotokoll;
CREATE TRIGGER workflows_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON workflows_workflowprotokoll
  FOR EACH ROW EXECUTE FUNCTION workflows_unveraenderlich();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS workflows_protokoll_unveraenderlich ON workflows_workflowprotokoll;
DROP FUNCTION IF EXISTS workflows_unveraenderlich();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("workflows", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
