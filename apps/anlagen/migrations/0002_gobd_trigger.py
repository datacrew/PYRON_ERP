"""GoBD-Schutz auf Datenbankebene (PostgreSQL), zusätzlich zum Schutz in den Modellen:

* AfA-Positionen und das Anlagenprotokoll sind reine Anfügetabellen (UPDATE/DELETE abgewiesen).
* AfA-Läufe: DELETE abgewiesen; ein stornierter Lauf ist unveränderlich; bei einem gebuchten Lauf sind nur das
  einmalige Setzen der Fibu-Buchung und der Übergang „Gebucht → Storniert“ mit den Stornofeldern erlaubt.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION anlagen_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'GoBD: % ist unveränderbar (nur Anfügen erlaubt)', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION anlagen_afalauf_schutz() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'GoBD: AfA-Läufe dürfen nicht gelöscht werden (Korrektur per Storno)';
  END IF;
  IF OLD.status = 'STORNIERT' THEN
    RAISE EXCEPTION 'GoBD: stornierter AfA-Lauf % ist unveränderbar', OLD.id;
  END IF;
  IF NEW.jahr <> OLD.jahr OR NEW.monat <> OLD.monat OR NEW.summe <> OLD.summe OR NEW.anzahl <> OLD.anzahl
     OR NEW.gebucht_am <> OLD.gebucht_am OR NEW.gebucht_von_id IS DISTINCT FROM OLD.gebucht_von_id
     OR (OLD.buchung_id IS NOT NULL AND NEW.buchung_id IS DISTINCT FROM OLD.buchung_id)
     OR NEW.status NOT IN ('GEBUCHT', 'STORNIERT') THEN
    RAISE EXCEPTION 'GoBD: gebuchter AfA-Lauf % ist unveränderbar (nur Storno)', OLD.id;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS anlagen_position_unveraenderlich ON anlagen_afaposition;
CREATE TRIGGER anlagen_position_unveraenderlich BEFORE UPDATE OR DELETE ON anlagen_afaposition
  FOR EACH ROW EXECUTE FUNCTION anlagen_unveraenderlich();

DROP TRIGGER IF EXISTS anlagen_protokoll_unveraenderlich ON anlagen_anlagenprotokoll;
CREATE TRIGGER anlagen_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON anlagen_anlagenprotokoll
  FOR EACH ROW EXECUTE FUNCTION anlagen_unveraenderlich();

DROP TRIGGER IF EXISTS anlagen_afalauf_gobd ON anlagen_afalauf;
CREATE TRIGGER anlagen_afalauf_gobd BEFORE UPDATE OR DELETE ON anlagen_afalauf
  FOR EACH ROW EXECUTE FUNCTION anlagen_afalauf_schutz();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS anlagen_position_unveraenderlich ON anlagen_afaposition;
DROP TRIGGER IF EXISTS anlagen_protokoll_unveraenderlich ON anlagen_anlagenprotokoll;
DROP TRIGGER IF EXISTS anlagen_afalauf_gobd ON anlagen_afalauf;
DROP FUNCTION IF EXISTS anlagen_unveraenderlich();
DROP FUNCTION IF EXISTS anlagen_afalauf_schutz();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("anlagen", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
