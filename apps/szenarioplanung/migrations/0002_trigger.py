"""Schutz der Szenarioplanung auf Datenbankebene (PostgreSQL), P6 D5.

* ``sz_protokoll_unveraenderlich``: Das Szenarioprotokoll ist nur fortschreibbar.
* ``sz_lauf_unveraenderlich``: Simulationsläufe (eingefrorene Annahmen, Datenstand, Ergebnis) sind nur
  fortschreibbar – ein festgehaltenes Ergebnis lässt sich nachträglich nicht schönen.
* ``sz_szenario_schutz``: Nummer und Anlagezeitpunkt sind unveränderlich, Szenarien sind nicht löschbar, ein
  abgeschlossenes Szenario ist vollständig unveränderlich (Entscheidungsgrundlage).
* ``sz_annahme_schutz``: Annahmen lassen sich nur anlegen, ändern oder entfernen, solange ihr Szenario im Entwurf
  ist; die Zuordnung zu einem Szenario ist fest.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION sz_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'Szenarioplanung: % ist unveränderlich', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION sz_szenario_schutz() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'Szenarioplanung: Szenarien können nicht gelöscht werden (verwerfen statt löschen)';
  END IF;
  IF NEW.nummer <> OLD.nummer OR NEW.erstellt_am <> OLD.erstellt_am THEN
    RAISE EXCEPTION 'Szenarioplanung: Nummer und Anlagezeitpunkt eines Szenarios sind unveränderlich';
  END IF;
  IF OLD.status = 'ABGESCHLOSSEN' THEN
    RAISE EXCEPTION 'Szenarioplanung: abgeschlossene Szenarien sind unveränderlich';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION sz_annahme_schutz() RETURNS trigger AS $$
DECLARE
  st varchar;
BEGIN
  IF TG_OP = 'UPDATE' AND NEW.szenario_id <> OLD.szenario_id THEN
    RAISE EXCEPTION 'Szenarioplanung: die Zuordnung einer Annahme zum Szenario ist unveränderlich';
  END IF;
  SELECT status INTO st FROM szenarioplanung_szenario
   WHERE id = CASE WHEN TG_OP = 'DELETE' THEN OLD.szenario_id ELSE NEW.szenario_id END;
  IF st IS DISTINCT FROM 'ENTWURF' THEN
    RAISE EXCEPTION 'Szenarioplanung: Annahmen sind nur im Entwurf änderbar';
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS sz_protokoll_unveraenderlich ON szenarioplanung_protokoll;
CREATE TRIGGER sz_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON szenarioplanung_protokoll
  FOR EACH ROW EXECUTE FUNCTION sz_unveraenderlich();
DROP TRIGGER IF EXISTS sz_lauf_unveraenderlich ON szenarioplanung_lauf;
CREATE TRIGGER sz_lauf_unveraenderlich BEFORE UPDATE OR DELETE ON szenarioplanung_lauf
  FOR EACH ROW EXECUTE FUNCTION sz_unveraenderlich();
DROP TRIGGER IF EXISTS sz_szenario_schutz ON szenarioplanung_szenario;
CREATE TRIGGER sz_szenario_schutz BEFORE UPDATE OR DELETE ON szenarioplanung_szenario
  FOR EACH ROW EXECUTE FUNCTION sz_szenario_schutz();
DROP TRIGGER IF EXISTS sz_annahme_schutz ON szenarioplanung_annahme;
CREATE TRIGGER sz_annahme_schutz BEFORE INSERT OR UPDATE OR DELETE ON szenarioplanung_annahme
  FOR EACH ROW EXECUTE FUNCTION sz_annahme_schutz();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS sz_protokoll_unveraenderlich ON szenarioplanung_protokoll;
DROP TRIGGER IF EXISTS sz_lauf_unveraenderlich ON szenarioplanung_lauf;
DROP TRIGGER IF EXISTS sz_szenario_schutz ON szenarioplanung_szenario;
DROP TRIGGER IF EXISTS sz_annahme_schutz ON szenarioplanung_annahme;
DROP FUNCTION IF EXISTS sz_unveraenderlich();
DROP FUNCTION IF EXISTS sz_szenario_schutz();
DROP FUNCTION IF EXISTS sz_annahme_schutz();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("szenarioplanung", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
