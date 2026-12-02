"""Schutz auf Datenbankebene (PostgreSQL), zusätzlich zum Schutz im Modell: Korrektur-, Zugriffs- und
Löschprotokoll sind reine Anfügetabellen. UPDATE wird immer abgewiesen; DELETE nur innerhalb eines Löschlaufs nach
Aufbewahrungsfrist (Transaktionsvariable ``erp.loeschlauf = '1'``, gesetzt ausschließlich vom Löschlauf-Service).
Das Löschprotokoll selbst ist nie löschbar."""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION zeiterfassung_unveraenderlich() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' AND TG_ARGV[0] = 'frist' AND current_setting('erp.loeschlauf', true) = '1' THEN
    RETURN OLD;
  END IF;
  RAISE EXCEPTION 'GoBD: % ist unveränderbar (nur Anfügen, Löschen nur im Löschlauf)', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS zeiterfassung_korrektur_unveraenderlich ON zeiterfassung_zeitkorrektur;
CREATE TRIGGER zeiterfassung_korrektur_unveraenderlich BEFORE UPDATE OR DELETE ON zeiterfassung_zeitkorrektur
  FOR EACH ROW EXECUTE FUNCTION zeiterfassung_unveraenderlich('frist');
DROP TRIGGER IF EXISTS zeiterfassung_zugriff_unveraenderlich ON zeiterfassung_zugriff;
CREATE TRIGGER zeiterfassung_zugriff_unveraenderlich BEFORE UPDATE OR DELETE ON zeiterfassung_zugriff
  FOR EACH ROW EXECUTE FUNCTION zeiterfassung_unveraenderlich('frist');
DROP TRIGGER IF EXISTS zeiterfassung_loeschlauf_unveraenderlich ON zeiterfassung_loeschlauf;
CREATE TRIGGER zeiterfassung_loeschlauf_unveraenderlich BEFORE UPDATE OR DELETE ON zeiterfassung_loeschlauf
  FOR EACH ROW EXECUTE FUNCTION zeiterfassung_unveraenderlich('nie');
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS zeiterfassung_korrektur_unveraenderlich ON zeiterfassung_zeitkorrektur;
DROP TRIGGER IF EXISTS zeiterfassung_zugriff_unveraenderlich ON zeiterfassung_zugriff;
DROP TRIGGER IF EXISTS zeiterfassung_loeschlauf_unveraenderlich ON zeiterfassung_loeschlauf;
DROP FUNCTION IF EXISTS zeiterfassung_unveraenderlich();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("zeiterfassung", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
