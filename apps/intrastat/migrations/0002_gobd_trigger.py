"""GoBD-Schutz auf Datenbankebene (PostgreSQL), P5 C2.

* ``intrastat_meldung_gobd``: Eine abgeschlossene Meldung ist samt Exportdateien und Prüfsummen weder änderbar noch
  löschbar. Beim Abschluss muss die gespeicherte SHA-256-Prüfsumme zu den Dateien passen.
* ``intrastat_position_gobd`` / ``intrastat_quelle_gobd``: Positionen und Vorgänge einer abgeschlossenen Meldung
  können weder angelegt noch geändert oder gelöscht werden. Korrekturen nur als Berichtigungsmeldung.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION intrastat_meldung_gobd() RETURNS trigger AS $$
BEGIN
  IF OLD.status = 'ABGESCHLOSSEN' THEN
    RAISE EXCEPTION 'GoBD: abgeschlossene Intrastat-Meldung % ist unveränderbar (Berichtigungsmeldung anlegen)',
      OLD.nummer;
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  IF NEW.status = 'ABGESCHLOSSEN' AND (
       NEW.xml_datei = '' OR NEW.csv_datei = ''
       OR NEW.pruefsumme_xml <> encode(sha256(convert_to(NEW.xml_datei, 'UTF8')), 'hex')
       OR NEW.pruefsumme_csv <> encode(sha256(convert_to(NEW.csv_datei, 'UTF8')), 'hex')) THEN
    RAISE EXCEPTION 'GoBD: Intrastat-Meldung % – Exportdateien fehlen oder Prüfsumme passt nicht', NEW.nummer;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION intrastat_kind_gobd() RETURNS trigger AS $$
DECLARE
  st text;
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') THEN
    SELECT status INTO st FROM intrastat_intrastatmeldung WHERE id = OLD.meldung_id;
    IF st = 'ABGESCHLOSSEN' THEN
      RAISE EXCEPTION 'GoBD: % gehört zu einer abgeschlossenen Intrastat-Meldung und ist unveränderbar', TG_TABLE_NAME;
    END IF;
  END IF;
  IF TG_OP IN ('INSERT', 'UPDATE') THEN
    SELECT status INTO st FROM intrastat_intrastatmeldung WHERE id = NEW.meldung_id;
    IF st = 'ABGESCHLOSSEN' THEN
      RAISE EXCEPTION 'GoBD: % – abgeschlossene Intrastat-Meldung kann nicht ergänzt werden', TG_TABLE_NAME;
    END IF;
    RETURN NEW;
  END IF;
  RETURN OLD;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS intrastat_meldung_gobd ON intrastat_intrastatmeldung;
CREATE TRIGGER intrastat_meldung_gobd BEFORE UPDATE OR DELETE ON intrastat_intrastatmeldung
  FOR EACH ROW EXECUTE FUNCTION intrastat_meldung_gobd();
DROP TRIGGER IF EXISTS intrastat_position_gobd ON intrastat_intrastatposition;
CREATE TRIGGER intrastat_position_gobd BEFORE INSERT OR UPDATE OR DELETE ON intrastat_intrastatposition
  FOR EACH ROW EXECUTE FUNCTION intrastat_kind_gobd();
DROP TRIGGER IF EXISTS intrastat_quelle_gobd ON intrastat_intrastatquelle;
CREATE TRIGGER intrastat_quelle_gobd BEFORE INSERT OR UPDATE OR DELETE ON intrastat_intrastatquelle
  FOR EACH ROW EXECUTE FUNCTION intrastat_kind_gobd();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS intrastat_meldung_gobd ON intrastat_intrastatmeldung;
DROP TRIGGER IF EXISTS intrastat_position_gobd ON intrastat_intrastatposition;
DROP TRIGGER IF EXISTS intrastat_quelle_gobd ON intrastat_intrastatquelle;
DROP FUNCTION IF EXISTS intrastat_meldung_gobd();
DROP FUNCTION IF EXISTS intrastat_kind_gobd();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("intrastat", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
