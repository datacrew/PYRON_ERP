"""GoBD-Schutz der Inventur auf Datenbankebene (PostgreSQL).

* Inventurprotokoll: weder Änderung noch Löschung (auch nicht per direktem SQL).
* Gebuchte oder stornierte Inventuren samt Positionen sind festgeschrieben. Korrekturen erfolgen ausschließlich
  als Gegenbuchung im Lagerjournal (bzw. über eine neue Inventur).
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION lager_inventurprotokoll_schutz() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'Inventurprotokoll: Eintrag % ist unveränderlich (% nicht erlaubt)', OLD.id, TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS lager_inventurprotokoll_unveraenderlich ON lager_inventurprotokoll;
CREATE TRIGGER lager_inventurprotokoll_unveraenderlich BEFORE UPDATE OR DELETE ON lager_inventurprotokoll
  FOR EACH ROW EXECUTE FUNCTION lager_inventurprotokoll_schutz();

CREATE OR REPLACE FUNCTION lager_inventur_schutz() RETURNS trigger AS $$
BEGIN
  IF OLD.status IN ('GEBUCHT', 'STORNIERT') THEN
    RAISE EXCEPTION 'Inventur % ist festgeschrieben (% nicht erlaubt) – Korrektur nur per Gegenbuchung',
      OLD.nummer, TG_OP;
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS lager_inventur_festgeschrieben ON lager_inventur;
CREATE TRIGGER lager_inventur_festgeschrieben BEFORE UPDATE OR DELETE ON lager_inventur
  FOR EACH ROW EXECUTE FUNCTION lager_inventur_schutz();

CREATE OR REPLACE FUNCTION lager_inventurposition_schutz() RETURNS trigger AS $$
DECLARE st varchar;
BEGIN
  SELECT status INTO st FROM lager_inventur WHERE id = OLD.inventur_id;
  IF st IN ('GEBUCHT', 'STORNIERT') THEN
    RAISE EXCEPTION 'Inventurposition % gehört zu einer festgeschriebenen Inventur (% nicht erlaubt)',
      OLD.id, TG_OP;
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS lager_inventurposition_festgeschrieben ON lager_inventurposition;
CREATE TRIGGER lager_inventurposition_festgeschrieben BEFORE UPDATE OR DELETE ON lager_inventurposition
  FOR EACH ROW EXECUTE FUNCTION lager_inventurposition_schutz();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS lager_inventurprotokoll_unveraenderlich ON lager_inventurprotokoll;
DROP FUNCTION IF EXISTS lager_inventurprotokoll_schutz();
DROP TRIGGER IF EXISTS lager_inventur_festgeschrieben ON lager_inventur;
DROP FUNCTION IF EXISTS lager_inventur_schutz();
DROP TRIGGER IF EXISTS lager_inventurposition_festgeschrieben ON lager_inventurposition;
DROP FUNCTION IF EXISTS lager_inventurposition_schutz();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("lager", "0004_inventur_ausbau")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
