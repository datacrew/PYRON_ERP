"""Schutz der Ausschussanalyse auf Datenbankebene (PostgreSQL), P6 D1.

* ``ausschuss_befund_schutz``: Befunde sind nie löschbar; die Rückmeldung eines Befunds ist unveränderlich.
  Abgeschlossene Befunde sind unveränderlich – erlaubt ist nur das Wiedereröffnen (Status → „OFFEN“) ohne
  gleichzeitige inhaltliche Änderung.
* ``ausschuss_protokoll_unveraenderlich``: Das Befundprotokoll ist nur fortschreibbar.
* ``ausschuss_fehlerart_schutz``: Code und Ausschussgrund einer Fehlerart sind unveränderlich, sobald Befunde auf sie
  verweisen (sonst würden bestehende Befunde nachträglich umklassifiziert).
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION ausschuss_befund_schutz() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'Ausschussanalyse: Befunde werden nicht gelöscht';
  END IF;
  IF NEW.rueckmeldung_id <> OLD.rueckmeldung_id THEN
    RAISE EXCEPTION 'Ausschussanalyse: die Rückmeldung eines Befunds ist unveränderlich';
  END IF;
  IF OLD.status = 'ABGESCHLOSSEN' THEN
    IF NEW.status <> 'OFFEN'
       OR NEW.fehlerart_id <> OLD.fehlerart_id OR NEW.ursache <> OLD.ursache OR NEW.massnahme <> OLD.massnahme
       OR NEW.achtd_id IS DISTINCT FROM OLD.achtd_id OR NEW.abweichung_id IS DISTINCT FROM OLD.abweichung_id
       OR NEW.erstellt_am <> OLD.erstellt_am OR NEW.erstellt_von_id IS DISTINCT FROM OLD.erstellt_von_id THEN
      RAISE EXCEPTION 'Ausschussanalyse: abgeschlossener Befund ist unveränderlich – bitte zuerst wiedereröffnen';
    END IF;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ausschuss_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'Ausschussanalyse: Protokoll (%) ist unveränderlich', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ausschuss_fehlerart_schutz() RETURNS trigger AS $$
BEGIN
  IF (NEW.code <> OLD.code OR NEW.grund <> OLD.grund)
     AND EXISTS (SELECT 1 FROM ausschuss_befund WHERE fehlerart_id = OLD.id) THEN
    RAISE EXCEPTION 'Ausschussanalyse: Code und Grund der Fehlerart % sind unveränderlich, da Befunde darauf verweisen', OLD.code;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS ausschuss_befund_schutz ON ausschuss_befund;
CREATE TRIGGER ausschuss_befund_schutz BEFORE UPDATE OR DELETE ON ausschuss_befund
  FOR EACH ROW EXECUTE FUNCTION ausschuss_befund_schutz();
DROP TRIGGER IF EXISTS ausschuss_protokoll_unveraenderlich ON ausschuss_befundprotokoll;
CREATE TRIGGER ausschuss_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON ausschuss_befundprotokoll
  FOR EACH ROW EXECUTE FUNCTION ausschuss_unveraenderlich();
DROP TRIGGER IF EXISTS ausschuss_fehlerart_schutz ON ausschuss_fehlerart;
CREATE TRIGGER ausschuss_fehlerart_schutz BEFORE UPDATE ON ausschuss_fehlerart
  FOR EACH ROW EXECUTE FUNCTION ausschuss_fehlerart_schutz();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS ausschuss_befund_schutz ON ausschuss_befund;
DROP TRIGGER IF EXISTS ausschuss_protokoll_unveraenderlich ON ausschuss_befundprotokoll;
DROP TRIGGER IF EXISTS ausschuss_fehlerart_schutz ON ausschuss_fehlerart;
DROP FUNCTION IF EXISTS ausschuss_befund_schutz();
DROP FUNCTION IF EXISTS ausschuss_unveraenderlich();
DROP FUNCTION IF EXISTS ausschuss_fehlerart_schutz();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("ausschuss", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
