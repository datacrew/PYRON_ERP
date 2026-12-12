"""GoBD-Schutz auf Datenbankebene (PostgreSQL), P5 E2.

* ``ustva_meldung_gobd``: Eine abgegebene Meldung ist samt Exportdateien, Prüfsummen und Steuerberater-Freigabe weder
  änderbar noch löschbar. Beim Übergang nach „ABGEGEBEN“ müssen XML/CSV vorhanden sein und die SHA-256-Prüfsummen
  passen; abgegeben werden kann nur eine freigegebene Meldung mit dokumentierter Freigabe (Name, Datum). Eine
  freigegebene Meldung ist nicht löschbar und darf nur abgegeben oder (Rücknahme) in den Entwurf zurückgesetzt werden.
* ``ustva_zeile_gobd``: Zeilen freigegebener/abgegebener Meldungen können weder angelegt noch geändert oder gelöscht
  werden.
* ``ustva_protokoll_unveraenderlich``: Protokolleinträge sind unveränderbar und nicht löschbar.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION ustva_meldung_gobd() RETURNS trigger AS $$
BEGIN
  IF OLD.status = 'ABGEGEBEN' THEN
    RAISE EXCEPTION 'GoBD: abgegebene Umsatzsteuer-Meldung % ist unveränderbar (Korrekturmeldung anlegen)', OLD.nummer;
  END IF;
  IF TG_OP = 'DELETE' THEN
    IF OLD.status = 'FREIGEGEBEN' THEN
      RAISE EXCEPTION 'GoBD: freigegebene Umsatzsteuer-Meldung % kann nicht gelöscht werden', OLD.nummer;
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.status = 'FREIGEGEBEN' THEN
    IF NEW.status = 'FREIGEGEBEN' THEN
      RAISE EXCEPTION 'GoBD: freigegebene Umsatzsteuer-Meldung % – nur Abgabe oder Rücknahme der Freigabe', OLD.nummer;
    END IF;
    IF NEW.status = 'ABGEGEBEN' AND (NEW.werte_pruefsumme <> OLD.werte_pruefsumme OR NEW.stb_name <> OLD.stb_name
        OR NEW.stb_datum IS DISTINCT FROM OLD.stb_datum OR NEW.summe_steuer <> OLD.summe_steuer
        OR NEW.summe_bemessung <> OLD.summe_bemessung) THEN
      RAISE EXCEPTION 'GoBD: Umsatzsteuer-Meldung % – Werte oder Freigabe bei der Abgabe verändert', OLD.nummer;
    END IF;
  END IF;
  IF NEW.status = 'ABGEGEBEN' THEN
    IF OLD.status <> 'FREIGEGEBEN' OR NEW.stb_name = '' OR NEW.stb_datum IS NULL THEN
      RAISE EXCEPTION 'GoBD: Umsatzsteuer-Meldung % – Abgabe nur nach dokumentierter Freigabe', NEW.nummer;
    END IF;
    IF NEW.xml_datei = '' OR NEW.csv_datei = ''
       OR NEW.pruefsumme_xml <> encode(sha256(convert_to(NEW.xml_datei, 'UTF8')), 'hex')
       OR NEW.pruefsumme_csv <> encode(sha256(convert_to(NEW.csv_datei, 'UTF8')), 'hex') THEN
      RAISE EXCEPTION 'GoBD: Umsatzsteuer-Meldung % – Exportdateien fehlen oder Prüfsumme passt nicht', NEW.nummer;
    END IF;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ustva_zeile_gobd() RETURNS trigger AS $$
DECLARE
  st text;
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') THEN
    SELECT status INTO st FROM ustva_ustmeldung WHERE id = OLD.meldung_id;
    IF st IN ('FREIGEGEBEN', 'ABGEGEBEN') THEN
      RAISE EXCEPTION 'GoBD: Meldezeile einer freigegebenen/abgegebenen Umsatzsteuer-Meldung ist unveränderbar';
    END IF;
  END IF;
  IF TG_OP IN ('INSERT', 'UPDATE') THEN
    SELECT status INTO st FROM ustva_ustmeldung WHERE id = NEW.meldung_id;
    IF st IN ('FREIGEGEBEN', 'ABGEGEBEN') THEN
      RAISE EXCEPTION 'GoBD: freigegebene/abgegebene Umsatzsteuer-Meldung kann nicht ergänzt werden';
    END IF;
    RETURN NEW;
  END IF;
  RETURN OLD;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ustva_protokoll_unveraenderlich() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND NEW.meldung_id IS NULL AND OLD.meldung_id IS NOT NULL
     AND NEW.aktion = OLD.aktion AND NEW.text = OLD.text AND NEW.meldung_nummer = OLD.meldung_nummer
     AND NEW.zeitpunkt = OLD.zeitpunkt AND NEW.benutzer_id IS NOT DISTINCT FROM OLD.benutzer_id THEN
    RETURN NEW;  -- ON DELETE SET NULL beim Verwerfen eines Entwurfs (Nummer bleibt erhalten)
  END IF;
  RAISE EXCEPTION 'GoBD: USt-Protokolleinträge sind unveränderbar';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS ustva_meldung_gobd ON ustva_ustmeldung;
CREATE TRIGGER ustva_meldung_gobd BEFORE UPDATE OR DELETE ON ustva_ustmeldung
  FOR EACH ROW EXECUTE FUNCTION ustva_meldung_gobd();
DROP TRIGGER IF EXISTS ustva_zeile_gobd ON ustva_ustmeldezeile;
CREATE TRIGGER ustva_zeile_gobd BEFORE INSERT OR UPDATE OR DELETE ON ustva_ustmeldezeile
  FOR EACH ROW EXECUTE FUNCTION ustva_zeile_gobd();
DROP TRIGGER IF EXISTS ustva_protokoll_unveraenderlich ON ustva_ustprotokoll;
CREATE TRIGGER ustva_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON ustva_ustprotokoll
  FOR EACH ROW EXECUTE FUNCTION ustva_protokoll_unveraenderlich();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS ustva_meldung_gobd ON ustva_ustmeldung;
DROP TRIGGER IF EXISTS ustva_zeile_gobd ON ustva_ustmeldezeile;
DROP TRIGGER IF EXISTS ustva_protokoll_unveraenderlich ON ustva_ustprotokoll;
DROP FUNCTION IF EXISTS ustva_meldung_gobd();
DROP FUNCTION IF EXISTS ustva_zeile_gobd();
DROP FUNCTION IF EXISTS ustva_protokoll_unveraenderlich();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("ustva", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
