"""Audit-Schutz auf Datenbankebene (PostgreSQL): Vorlagenversionen und Etikettenprotokoll sind reine Anfügetabellen."""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION etiketten_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'GoBD: % ist unveränderbar (nur Anfügen erlaubt)', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS etiketten_version_unveraenderlich ON etiketten_vorlagenversion;
CREATE TRIGGER etiketten_version_unveraenderlich BEFORE UPDATE OR DELETE ON etiketten_vorlagenversion
  FOR EACH ROW EXECUTE FUNCTION etiketten_unveraenderlich();

DROP TRIGGER IF EXISTS etiketten_druck_unveraenderlich ON etiketten_etikettendruck;
CREATE TRIGGER etiketten_druck_unveraenderlich BEFORE UPDATE OR DELETE ON etiketten_etikettendruck
  FOR EACH ROW EXECUTE FUNCTION etiketten_unveraenderlich();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS etiketten_version_unveraenderlich ON etiketten_vorlagenversion;
DROP TRIGGER IF EXISTS etiketten_druck_unveraenderlich ON etiketten_etikettendruck;
DROP FUNCTION IF EXISTS etiketten_unveraenderlich();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("etiketten", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
