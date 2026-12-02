"""GoBD-Schutz auf Datenbankebene (PostgreSQL): festgeschriebene Lieferantenbewertungen und das
Qualitätsprotokoll sind reine Anfügetabellen – UPDATE und DELETE werden vom Trigger abgewiesen
(zusätzlich zum Schutz in ``save()``/``delete()`` der Modelle)."""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION qualitaet_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'GoBD: % ist unveränderbar (nur Anfügen erlaubt)', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS qualitaet_bewertung_unveraenderlich ON qualitaet_lieferantenbewertung;
CREATE TRIGGER qualitaet_bewertung_unveraenderlich BEFORE UPDATE OR DELETE ON qualitaet_lieferantenbewertung
  FOR EACH ROW EXECUTE FUNCTION qualitaet_unveraenderlich();

DROP TRIGGER IF EXISTS qualitaet_protokoll_unveraenderlich ON qualitaet_qualitaetsprotokoll;
CREATE TRIGGER qualitaet_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON qualitaet_qualitaetsprotokoll
  FOR EACH ROW EXECUTE FUNCTION qualitaet_unveraenderlich();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS qualitaet_bewertung_unveraenderlich ON qualitaet_lieferantenbewertung;
DROP TRIGGER IF EXISTS qualitaet_protokoll_unveraenderlich ON qualitaet_qualitaetsprotokoll;
DROP FUNCTION IF EXISTS qualitaet_unveraenderlich();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("qualitaet", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
