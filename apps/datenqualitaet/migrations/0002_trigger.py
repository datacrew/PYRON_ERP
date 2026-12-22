"""Schutz des Datenqualitäts-Cockpits auf Datenbankebene (PostgreSQL), P6 D4.

* ``dq_protokoll_unveraenderlich``: Das Datenqualitätsprotokoll (Feststellung, Behebung, Statuswechsel,
  Zuweisungen, Notizen) ist nur fortschreibbar.
* ``dq_lauf_unveraenderlich``: Prüfläufe mit ihren Summen sind nur fortschreibbar.
* ``dq_befund_schutz``: Prüfregel, Befundschlüssel und Zeitpunkt der ersten Feststellung eines Befunds sind
  unveränderlich; Befunde sind nicht löschbar – so bleibt nachvollziehbar, seit wann ein Mangel bestand und wer ihn
  wie bearbeitet hat.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION dq_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'Datenqualität: % ist unveränderlich', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION dq_befund_schutz() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'Datenqualität: Befunde können nicht gelöscht werden';
  END IF;
  IF NEW.regel <> OLD.regel OR NEW.schluessel <> OLD.schluessel OR NEW.erstmals_am <> OLD.erstmals_am THEN
    RAISE EXCEPTION 'Datenqualität: Prüfregel, Befundschlüssel und erste Feststellung sind unveränderlich';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS dq_protokoll_unveraenderlich ON datenqualitaet_protokoll;
CREATE TRIGGER dq_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON datenqualitaet_protokoll
  FOR EACH ROW EXECUTE FUNCTION dq_unveraenderlich();
DROP TRIGGER IF EXISTS dq_lauf_unveraenderlich ON datenqualitaet_lauf;
CREATE TRIGGER dq_lauf_unveraenderlich BEFORE UPDATE OR DELETE ON datenqualitaet_lauf
  FOR EACH ROW EXECUTE FUNCTION dq_unveraenderlich();
DROP TRIGGER IF EXISTS dq_befund_schutz ON datenqualitaet_befund;
CREATE TRIGGER dq_befund_schutz BEFORE UPDATE OR DELETE ON datenqualitaet_befund
  FOR EACH ROW EXECUTE FUNCTION dq_befund_schutz();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS dq_protokoll_unveraenderlich ON datenqualitaet_protokoll;
DROP TRIGGER IF EXISTS dq_lauf_unveraenderlich ON datenqualitaet_lauf;
DROP TRIGGER IF EXISTS dq_befund_schutz ON datenqualitaet_befund;
DROP FUNCTION IF EXISTS dq_unveraenderlich();
DROP FUNCTION IF EXISTS dq_befund_schutz();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("datenqualitaet", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
