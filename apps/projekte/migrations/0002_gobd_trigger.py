"""GoBD-Schutz auf Datenbankebene (PostgreSQL), zusätzlich zum Schutz in den Modellen: Projektbuchungen und das
Projektprotokoll sind reine Anfügetabellen (UPDATE/DELETE werden abgewiesen, Korrektur per Gegenbuchung)."""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION projekte_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'GoBD: % ist unveränderbar (nur Anfügen erlaubt)', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS projekte_buchung_unveraenderlich ON projekte_projektbuchung;
CREATE TRIGGER projekte_buchung_unveraenderlich BEFORE UPDATE OR DELETE ON projekte_projektbuchung
  FOR EACH ROW EXECUTE FUNCTION projekte_unveraenderlich();

DROP TRIGGER IF EXISTS projekte_protokoll_unveraenderlich ON projekte_projektprotokoll;
CREATE TRIGGER projekte_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON projekte_projektprotokoll
  FOR EACH ROW EXECUTE FUNCTION projekte_unveraenderlich();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS projekte_buchung_unveraenderlich ON projekte_projektbuchung;
DROP TRIGGER IF EXISTS projekte_protokoll_unveraenderlich ON projekte_projektprotokoll;
DROP FUNCTION IF EXISTS projekte_unveraenderlich();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("projekte", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
