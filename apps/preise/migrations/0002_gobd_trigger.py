"""GoBD-Schutz auf Datenbankebene (PostgreSQL), P5 E5.

``preise_protokoll_unveraenderlich``: Einträge des Preisprotokolls sind weder änderbar noch löschbar. Erlaubt bleibt
nur das automatische Leeren des Benutzerverweises (ON DELETE SET NULL).
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION preise_unveraenderlich() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND NEW.benutzer_id IS NULL
     AND (to_jsonb(OLD) - 'benutzer_id') = (to_jsonb(NEW) - 'benutzer_id') THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'GoBD: Preisprotokoll ist unveränderbar';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS preise_protokoll_unveraenderlich ON preise_preisprotokoll;
CREATE TRIGGER preise_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON preise_preisprotokoll
  FOR EACH ROW EXECUTE FUNCTION preise_unveraenderlich();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS preise_protokoll_unveraenderlich ON preise_preisprotokoll;
DROP FUNCTION IF EXISTS preise_unveraenderlich();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("preise", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
