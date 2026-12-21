"""Schutz freigegebener Schichtpläne auf Datenbankebene (PostgreSQL), P6 C3 – zusätzlich zur Prüfung im Service.

* ``schichtplanung_plan_gobd``: Freigegebene Pläne sind weder änderbar noch löschbar. Einzige Ausnahme ist der
  Übergang FREIGEGEBEN → ERSETZT bei der Freigabe einer neuen Version; dabei dürfen sich nur Status und
  „Ersetzt am“ ändern. Ersetzte Pläne sind vollständig unveränderlich. Bei der Freigabe müssen Nummer,
  Freigabezeitpunkt und Prüfsumme (SHA-256 über Kopf und Einsätze, berechnet in ``services.pruefsumme_plan``,
  nachgeprüft von ``erp_pruefen``) vorhanden sein.
* ``schichtplanung_einsatz_gobd``: Einsätze freigegebener oder ersetzter Pläne können weder angelegt, geändert noch
  gelöscht werden. Änderungen laufen über einen genehmigten Schichttausch oder eine neue Planversion.
* ``schichtplanung_protokoll_unveraenderlich``: Das Schichtplanprotokoll ist eine reine Anfügetabelle.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION schichtplanung_plan_gobd() RETURNS trigger AS $$
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') AND OLD.status = 'ERSETZT' THEN
    RAISE EXCEPTION 'Schichtplan % ist durch eine neue Version ersetzt und unveränderlich', OLD.nummer;
  END IF;
  IF TG_OP = 'DELETE' THEN
    IF OLD.status = 'FREIGEGEBEN' THEN
      RAISE EXCEPTION 'Freigegebener Schichtplan % kann nicht gelöscht werden', OLD.nummer;
    END IF;
    RETURN OLD;
  END IF;
  IF TG_OP = 'UPDATE' AND OLD.status = 'FREIGEGEBEN' THEN
    IF NEW.status <> 'ERSETZT' OR NEW.ersetzt_am IS NULL
       OR (to_jsonb(NEW) - 'status' - 'ersetzt_am') <> (to_jsonb(OLD) - 'status' - 'ersetzt_am') THEN
      RAISE EXCEPTION 'Freigegebener Schichtplan % ist unveränderlich – Änderungen nur über eine neue Version', OLD.nummer;
    END IF;
    RETURN NEW;
  END IF;
  IF NEW.status = 'ERSETZT' THEN
    RAISE EXCEPTION 'Nur ein freigegebener Schichtplan kann ersetzt werden';
  END IF;
  IF NEW.status = 'FREIGEGEBEN' AND (NEW.nummer = '' OR NEW.freigegeben_am IS NULL OR length(NEW.pruefsumme) <> 64) THEN
    RAISE EXCEPTION 'Schichtplan: Nummer, Freigabezeitpunkt oder Prüfsumme fehlt';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION schichtplanung_einsatz_gobd() RETURNS trigger AS $$
DECLARE
  st varchar;
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') THEN
    SELECT status INTO st FROM schichtplanung_plan WHERE id = OLD.plan_id;
    IF st IN ('FREIGEGEBEN', 'ERSETZT') THEN
      RAISE EXCEPTION 'Einsätze eines freigegebenen Schichtplans sind unveränderlich – Schichttausch oder neue Version';
    END IF;
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  SELECT status INTO st FROM schichtplanung_plan WHERE id = NEW.plan_id;
  IF st IN ('FREIGEGEBEN', 'ERSETZT') THEN
    RAISE EXCEPTION 'Einem freigegebenen Schichtplan können keine Einsätze hinzugefügt werden';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION schichtplanung_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'Schichtplanung: Protokolleinträge (%) sind unveränderlich', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS schichtplanung_plan_gobd ON schichtplanung_plan;
CREATE TRIGGER schichtplanung_plan_gobd BEFORE INSERT OR UPDATE OR DELETE ON schichtplanung_plan
  FOR EACH ROW EXECUTE FUNCTION schichtplanung_plan_gobd();
DROP TRIGGER IF EXISTS schichtplanung_einsatz_gobd ON schichtplanung_einsatz;
CREATE TRIGGER schichtplanung_einsatz_gobd BEFORE INSERT OR UPDATE OR DELETE ON schichtplanung_einsatz
  FOR EACH ROW EXECUTE FUNCTION schichtplanung_einsatz_gobd();
DROP TRIGGER IF EXISTS schichtplanung_protokoll_unveraenderlich ON schichtplanung_schichtplanprotokoll;
CREATE TRIGGER schichtplanung_protokoll_unveraenderlich BEFORE UPDATE OR DELETE
  ON schichtplanung_schichtplanprotokoll FOR EACH ROW EXECUTE FUNCTION schichtplanung_unveraenderlich();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS schichtplanung_plan_gobd ON schichtplanung_plan;
DROP TRIGGER IF EXISTS schichtplanung_einsatz_gobd ON schichtplanung_einsatz;
DROP TRIGGER IF EXISTS schichtplanung_protokoll_unveraenderlich ON schichtplanung_schichtplanprotokoll;
DROP FUNCTION IF EXISTS schichtplanung_plan_gobd();
DROP FUNCTION IF EXISTS schichtplanung_einsatz_gobd();
DROP FUNCTION IF EXISTS schichtplanung_unveraenderlich();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("schichtplanung", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
