"""Schutz der Benachrichtigungszentrale auf Datenbankebene (PostgreSQL), P6 D3.

* ``bn_protokoll_unveraenderlich``: Das Benachrichtigungsprotokoll (Abgleichläufe, manuelle Aktionen) ist nur
  fortschreibbar.
* ``bn_benachrichtigung_schutz``: Empfänger, Vorgangsschlüssel und Zeitpunkt der ersten Meldung einer
  Benachrichtigung sind unveränderlich – Zuständigkeit und Erledigung bleiben so je Vorgang nachvollziehbar.
  Löschen ist nur zusammen mit dem Benutzerkonto (CASCADE) vorgesehen und wird nicht verhindert.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION bn_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'Benachrichtigungen: Protokoll (%) ist unveränderlich', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION bn_benachrichtigung_schutz() RETURNS trigger AS $$
BEGIN
  IF NEW.empfaenger_id <> OLD.empfaenger_id OR NEW.schluessel <> OLD.schluessel
     OR NEW.erstmals_am <> OLD.erstmals_am THEN
    RAISE EXCEPTION 'Benachrichtigungen: Empfänger, Vorgang und erste Meldung sind unveränderlich';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS bn_protokoll_unveraenderlich ON benachrichtigungen_protokoll;
CREATE TRIGGER bn_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON benachrichtigungen_protokoll
  FOR EACH ROW EXECUTE FUNCTION bn_unveraenderlich();
DROP TRIGGER IF EXISTS bn_benachrichtigung_schutz ON benachrichtigungen_benachrichtigung;
CREATE TRIGGER bn_benachrichtigung_schutz BEFORE UPDATE ON benachrichtigungen_benachrichtigung
  FOR EACH ROW EXECUTE FUNCTION bn_benachrichtigung_schutz();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS bn_protokoll_unveraenderlich ON benachrichtigungen_protokoll;
DROP TRIGGER IF EXISTS bn_benachrichtigung_schutz ON benachrichtigungen_benachrichtigung;
DROP FUNCTION IF EXISTS bn_unveraenderlich();
DROP FUNCTION IF EXISTS bn_benachrichtigung_schutz();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("benachrichtigungen", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
