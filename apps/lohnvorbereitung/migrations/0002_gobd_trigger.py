"""Schutz freigegebener Lohnvorbereitungsdaten auf Datenbankebene (PostgreSQL), P6 C4 – zusätzlich zur Prüfung im
Service:

* ``lohnvorbereitung_mindestlohn_gobd``: Freigegebene Mindestlohn-Regelstände sind weder änderbar noch löschbar;
  bei der Freigabe müssen Freigabezeitpunkt und Prüfsumme vorhanden sein.
* ``lohnvorbereitung_lohnperiode_gobd``: Freigegebene Lohnperioden sind weder änderbar noch löschbar. Einzige
  Ausnahme ist der Übergang FREIGEGEBEN → ERSETZT bei der Freigabe einer Korrekturversion; dabei dürfen sich nur
  Status und „Ersetzt am“ ändern. Ersetzte Perioden sind vollständig unveränderlich. Bei der Freigabe müssen
  Nummer, Freigabezeitpunkt und Prüfsumme (SHA-256 über Kopf, Positionen und Prüfergebnisse, berechnet in
  ``services.pruefsumme_periode``, nachgeprüft von ``erp_pruefen``) vorhanden sein.
* ``lohnvorbereitung_lohnposition_gobd`` / ``lohnvorbereitung_personenergebnis_gobd``: Positionen und
  Prüfergebnisse freigegebener oder ersetzter Perioden können weder angelegt, geändert noch gelöscht werden.
* ``lohnvorbereitung_uebergabe_unveraenderlich``: Übergaben (archivierte Exportdateien mit SHA-256) sind reine
  Anfügedaten und nur für freigegebene Perioden zulässig.
* ``lohnvorbereitung_protokoll_unveraenderlich``: Das Lohnprotokoll ist eine reine Anfügetabelle.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION lohnvorbereitung_mindestlohn_gobd() RETURNS trigger AS $$
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') AND OLD.status = 'FREIGEGEBEN' THEN
    RAISE EXCEPTION 'Freigegebener Mindestlohn-Regelstand ab % ist unveränderlich', OLD.gueltig_ab;
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  IF NEW.status = 'FREIGEGEBEN' AND (NEW.freigegeben_am IS NULL OR length(NEW.pruefsumme) <> 64) THEN
    RAISE EXCEPTION 'Mindestlohn-Regelstand: Freigabezeitpunkt oder Prüfsumme fehlt';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION lohnvorbereitung_lohnperiode_gobd() RETURNS trigger AS $$
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') AND OLD.status = 'ERSETZT' THEN
    RAISE EXCEPTION 'Lohnperiode % ist durch eine Korrekturversion ersetzt und unveränderlich', OLD.nummer;
  END IF;
  IF TG_OP = 'DELETE' THEN
    IF OLD.status = 'FREIGEGEBEN' THEN
      RAISE EXCEPTION 'Freigegebene Lohnperiode % kann nicht gelöscht werden', OLD.nummer;
    END IF;
    RETURN OLD;
  END IF;
  IF TG_OP = 'UPDATE' AND OLD.status = 'FREIGEGEBEN' THEN
    IF NEW.status <> 'ERSETZT' OR NEW.ersetzt_am IS NULL
       OR (to_jsonb(NEW) - 'status' - 'ersetzt_am') <> (to_jsonb(OLD) - 'status' - 'ersetzt_am') THEN
      RAISE EXCEPTION 'Freigegebene Lohnperiode % ist unveränderlich – Änderungen nur über eine Korrekturversion', OLD.nummer;
    END IF;
    RETURN NEW;
  END IF;
  IF NEW.status = 'ERSETZT' THEN
    RAISE EXCEPTION 'Nur eine freigegebene Lohnperiode kann ersetzt werden';
  END IF;
  IF NEW.status = 'FREIGEGEBEN' AND (NEW.nummer = '' OR NEW.freigegeben_am IS NULL OR length(NEW.pruefsumme) <> 64) THEN
    RAISE EXCEPTION 'Lohnperiode: Nummer, Freigabezeitpunkt oder Prüfsumme fehlt';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION lohnvorbereitung_periodendaten_gobd() RETURNS trigger AS $$
DECLARE
  st varchar;
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') THEN
    SELECT status INTO st FROM lohnvorbereitung_lohnperiode WHERE id = OLD.periode_id;
    IF st IN ('FREIGEGEBEN', 'ERSETZT') THEN
      RAISE EXCEPTION 'Daten einer freigegebenen Lohnperiode (%) sind unveränderlich – Korrekturversion anlegen', TG_TABLE_NAME;
    END IF;
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  SELECT status INTO st FROM lohnvorbereitung_lohnperiode WHERE id = NEW.periode_id;
  IF st IN ('FREIGEGEBEN', 'ERSETZT') THEN
    RAISE EXCEPTION 'Einer freigegebenen Lohnperiode können keine Daten (%) hinzugefügt werden', TG_TABLE_NAME;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION lohnvorbereitung_uebergabe_unveraenderlich() RETURNS trigger AS $$
DECLARE
  st varchar;
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') THEN
    RAISE EXCEPTION 'Übergabe % ist unveränderlich archiviert', OLD.nummer;
  END IF;
  SELECT status INTO st FROM lohnvorbereitung_lohnperiode WHERE id = NEW.periode_id;
  IF st IS DISTINCT FROM 'FREIGEGEBEN' THEN
    RAISE EXCEPTION 'Übergeben werden kann nur eine freigegebene Lohnperiode';
  END IF;
  IF length(NEW.sha256) <> 64 THEN
    RAISE EXCEPTION 'Übergabe: SHA-256 der Exportdatei fehlt';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION lohnvorbereitung_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'Lohnvorbereitung: Protokolleinträge (%) sind unveränderlich', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS lohnvorbereitung_mindestlohn_gobd ON lohnvorbereitung_mindestlohnsatz;
CREATE TRIGGER lohnvorbereitung_mindestlohn_gobd BEFORE INSERT OR UPDATE OR DELETE ON lohnvorbereitung_mindestlohnsatz
  FOR EACH ROW EXECUTE FUNCTION lohnvorbereitung_mindestlohn_gobd();
DROP TRIGGER IF EXISTS lohnvorbereitung_lohnperiode_gobd ON lohnvorbereitung_lohnperiode;
CREATE TRIGGER lohnvorbereitung_lohnperiode_gobd BEFORE INSERT OR UPDATE OR DELETE ON lohnvorbereitung_lohnperiode
  FOR EACH ROW EXECUTE FUNCTION lohnvorbereitung_lohnperiode_gobd();
DROP TRIGGER IF EXISTS lohnvorbereitung_lohnposition_gobd ON lohnvorbereitung_lohnposition;
CREATE TRIGGER lohnvorbereitung_lohnposition_gobd BEFORE INSERT OR UPDATE OR DELETE ON lohnvorbereitung_lohnposition
  FOR EACH ROW EXECUTE FUNCTION lohnvorbereitung_periodendaten_gobd();
DROP TRIGGER IF EXISTS lohnvorbereitung_personenergebnis_gobd ON lohnvorbereitung_personenergebnis;
CREATE TRIGGER lohnvorbereitung_personenergebnis_gobd BEFORE INSERT OR UPDATE OR DELETE
  ON lohnvorbereitung_personenergebnis FOR EACH ROW EXECUTE FUNCTION lohnvorbereitung_periodendaten_gobd();
DROP TRIGGER IF EXISTS lohnvorbereitung_uebergabe_unveraenderlich ON lohnvorbereitung_uebergabe;
CREATE TRIGGER lohnvorbereitung_uebergabe_unveraenderlich BEFORE INSERT OR UPDATE OR DELETE
  ON lohnvorbereitung_uebergabe FOR EACH ROW EXECUTE FUNCTION lohnvorbereitung_uebergabe_unveraenderlich();
DROP TRIGGER IF EXISTS lohnvorbereitung_protokoll_unveraenderlich ON lohnvorbereitung_lohnprotokoll;
CREATE TRIGGER lohnvorbereitung_protokoll_unveraenderlich BEFORE UPDATE OR DELETE
  ON lohnvorbereitung_lohnprotokoll FOR EACH ROW EXECUTE FUNCTION lohnvorbereitung_unveraenderlich();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS lohnvorbereitung_mindestlohn_gobd ON lohnvorbereitung_mindestlohnsatz;
DROP TRIGGER IF EXISTS lohnvorbereitung_lohnperiode_gobd ON lohnvorbereitung_lohnperiode;
DROP TRIGGER IF EXISTS lohnvorbereitung_lohnposition_gobd ON lohnvorbereitung_lohnposition;
DROP TRIGGER IF EXISTS lohnvorbereitung_personenergebnis_gobd ON lohnvorbereitung_personenergebnis;
DROP TRIGGER IF EXISTS lohnvorbereitung_uebergabe_unveraenderlich ON lohnvorbereitung_uebergabe;
DROP TRIGGER IF EXISTS lohnvorbereitung_protokoll_unveraenderlich ON lohnvorbereitung_lohnprotokoll;
DROP FUNCTION IF EXISTS lohnvorbereitung_mindestlohn_gobd();
DROP FUNCTION IF EXISTS lohnvorbereitung_lohnperiode_gobd();
DROP FUNCTION IF EXISTS lohnvorbereitung_periodendaten_gobd();
DROP FUNCTION IF EXISTS lohnvorbereitung_uebergabe_unveraenderlich();
DROP FUNCTION IF EXISTS lohnvorbereitung_unveraenderlich();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("lohnvorbereitung", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
