"""GoBD-Schutz auf Datenbankebene (PostgreSQL), P5 D1.

* ``kalkulation_bab_gobd``: Eine abgeschlossene BAB-Periode ist weder änderbar noch löschbar. Beim Abschluss muss die
  SHA-256-Prüfsumme zum gespeicherten Ergebnis passen.
* ``kalkulation_babzeile_gobd``: Zusätzliche Kosten einer abgeschlossenen Periode können weder angelegt noch geändert
  oder gelöscht werden.
* ``kalkulation_kalkulation_gobd``: Festgeschriebene Kalkulationen (Momentaufnahme inkl. Sätzen) sind unveränderbar und
  unlöschbar; die Prüfsumme muss zum Ergebnis passen. Damit wirken spätere Satzänderungen nie zurück.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION kalkulation_bab_gobd() RETURNS trigger AS $$
BEGIN
  IF OLD.status = 'ABGESCHLOSSEN' THEN
    RAISE EXCEPTION 'GoBD: abgeschlossene BAB-Periode %/% ist gesperrt', lpad(OLD.monat::text, 2, '0'), OLD.jahr;
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  IF NEW.status = 'ABGESCHLOSSEN' AND (NEW.ergebnis_json = ''
       OR NEW.pruefsumme <> encode(sha256(convert_to(NEW.ergebnis_json, 'UTF8')), 'hex')) THEN
    RAISE EXCEPTION 'GoBD: BAB-Periode %/% – Ergebnis fehlt oder Prüfsumme passt nicht',
      lpad(NEW.monat::text, 2, '0'), NEW.jahr;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION kalkulation_babzeile_gobd() RETURNS trigger AS $$
DECLARE
  st text;
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') THEN
    SELECT status INTO st FROM kalkulation_babperiode WHERE id = OLD.periode_id;
    IF st = 'ABGESCHLOSSEN' THEN
      RAISE EXCEPTION 'GoBD: Kosten einer abgeschlossenen BAB-Periode sind unveränderbar';
    END IF;
  END IF;
  IF TG_OP IN ('INSERT', 'UPDATE') THEN
    SELECT status INTO st FROM kalkulation_babperiode WHERE id = NEW.periode_id;
    IF st = 'ABGESCHLOSSEN' THEN
      RAISE EXCEPTION 'GoBD: abgeschlossene BAB-Periode kann nicht ergänzt werden';
    END IF;
    RETURN NEW;
  END IF;
  RETURN OLD;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION kalkulation_kalkulation_gobd() RETURNS trigger AS $$
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') AND OLD.status = 'FESTGESCHRIEBEN' THEN
    RAISE EXCEPTION 'GoBD: festgeschriebene Kalkulation % ist unveränderbar', OLD.nummer;
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  IF NEW.status = 'FESTGESCHRIEBEN' AND (NEW.ergebnis_json = ''
       OR NEW.pruefsumme <> encode(sha256(convert_to(NEW.ergebnis_json, 'UTF8')), 'hex')) THEN
    RAISE EXCEPTION 'GoBD: Kalkulation % – Ergebnis fehlt oder Prüfsumme passt nicht', NEW.nummer;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS kalkulation_bab_gobd ON kalkulation_babperiode;
CREATE TRIGGER kalkulation_bab_gobd BEFORE UPDATE OR DELETE ON kalkulation_babperiode
  FOR EACH ROW EXECUTE FUNCTION kalkulation_bab_gobd();
DROP TRIGGER IF EXISTS kalkulation_babzeile_gobd ON kalkulation_babkostenzeile;
CREATE TRIGGER kalkulation_babzeile_gobd BEFORE INSERT OR UPDATE OR DELETE ON kalkulation_babkostenzeile
  FOR EACH ROW EXECUTE FUNCTION kalkulation_babzeile_gobd();
DROP TRIGGER IF EXISTS kalkulation_kalkulation_gobd ON kalkulation_kalkulation;
CREATE TRIGGER kalkulation_kalkulation_gobd BEFORE INSERT OR UPDATE OR DELETE ON kalkulation_kalkulation
  FOR EACH ROW EXECUTE FUNCTION kalkulation_kalkulation_gobd();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS kalkulation_bab_gobd ON kalkulation_babperiode;
DROP TRIGGER IF EXISTS kalkulation_babzeile_gobd ON kalkulation_babkostenzeile;
DROP TRIGGER IF EXISTS kalkulation_kalkulation_gobd ON kalkulation_kalkulation;
DROP FUNCTION IF EXISTS kalkulation_bab_gobd();
DROP FUNCTION IF EXISTS kalkulation_babzeile_gobd();
DROP FUNCTION IF EXISTS kalkulation_kalkulation_gobd();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("kalkulation", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
