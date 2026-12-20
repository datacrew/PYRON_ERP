"""GoBD-analoger Schutz des Schichtübergabebuchs auf Datenbankebene (PostgreSQL), P6 A3.

* ``schichtbuch_version_gobd``: Freigegebene Eintragsversionen sind weder änderbar noch löschbar. Bei der Freigabe
  muss die SHA-256-Prüfsumme zu den Inhaltsfeldern passen (gleiche Berechnung wie
  ``EintragVersion.pruefsumme_berechnen``). Korrekturen sind nur als neue Version möglich.
* ``schichtbuch_eintrag_gobd``: Ein Eintrag mit freigegebener Version ist nicht löschbar, seine Nummer nicht änderbar.
* ``schichtbuch_verlauf_unveraenderlich`` / ``schichtbuch_lesebestaetigung_unveraenderlich`` /
  ``schichtbuch_uebernahme_unveraenderlich``: reine Protokolle – nur Anlage, keine Änderung/Löschung.
* ``schichtbuch_uebergabe_gobd``: Abgeschlossene Übergaben sind unveränderbar und unlöschbar; beim Abschluss muss die
  Prüfsumme zum festgeschriebenen Inhalt passen.
* ``schichtbuch_punkt_gobd``: Punkte einer abgeschlossenen Übergabe können weder ergänzt, geändert noch gelöscht werden.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION schichtbuch_version_gobd() RETURNS trigger AS $$
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') AND OLD.status = 'FREIGEGEBEN' THEN
    RAISE EXCEPTION 'GoBD: freigegebener Schichtbuch-Eintrag (Version %) ist unveränderlich – Korrektur als neue Version', OLD.version;
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  IF NEW.status = 'FREIGEGEBEN' AND NEW.pruefsumme <> encode(sha256(convert_to(concat_ws(chr(31),
       NEW.eintrag_id::text, NEW.version::text, coalesce(NEW.vorgaenger_id::text, ''), NEW.kategorie, NEW.titel,
       NEW.text, to_char(NEW.datum, 'YYYY-MM-DD'), NEW.schicht_id::text, coalesce(NEW.linie_id::text, ''),
       coalesce(NEW.arbeitsplatz_id::text, ''), coalesce(NEW.fertigungsauftrag_id::text, ''),
       coalesce(NEW.wartungsauftrag_id::text, ''), coalesce(NEW.stoermeldung_id::text, ''),
       CASE WHEN NEW.lesebestaetigung THEN '1' ELSE '0' END, NEW.korrekturgrund,
       coalesce(NEW.erstellt_von_id::text, '')), 'UTF8')), 'hex') THEN
    RAISE EXCEPTION 'GoBD: Schichtbuch-Eintrag – Prüfsumme der Version % passt nicht zum Inhalt', NEW.version;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION schichtbuch_eintrag_gobd() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF EXISTS (SELECT 1 FROM schichtbuch_eintragversion WHERE eintrag_id = OLD.id AND status = 'FREIGEGEBEN') THEN
      RAISE EXCEPTION 'GoBD: freigegebener Schichtbuch-Eintrag % kann nicht gelöscht werden', OLD.nummer;
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.nummer IS NOT NULL AND NEW.nummer IS DISTINCT FROM OLD.nummer THEN
    RAISE EXCEPTION 'GoBD: Nummer des Schichtbuch-Eintrags % ist unveränderlich', OLD.nummer;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION schichtbuch_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'Schichtbuch: Protokolleinträge (%) sind unveränderlich', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION schichtbuch_uebergabe_gobd() RETURNS trigger AS $$
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') AND OLD.status = 'ABGESCHLOSSEN' THEN
    RAISE EXCEPTION 'GoBD: abgeschlossene Schichtübergabe % ist unveränderlich', OLD.nummer;
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  IF NEW.status = 'ABGESCHLOSSEN' AND (NEW.inhalt = '' OR NEW.nummer IS NULL
       OR NEW.pruefsumme <> encode(sha256(convert_to(NEW.inhalt, 'UTF8')), 'hex')) THEN
    RAISE EXCEPTION 'GoBD: Schichtübergabe – Inhalt, Nummer oder Prüfsumme fehlt bzw. passt nicht';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION schichtbuch_punkt_gobd() RETURNS trigger AS $$
DECLARE
  st text;
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') THEN
    SELECT status INTO st FROM schichtbuch_uebergabe WHERE id = OLD.uebergabe_id;
    IF st = 'ABGESCHLOSSEN' THEN
      RAISE EXCEPTION 'GoBD: Punkte einer abgeschlossenen Schichtübergabe sind unveränderlich';
    END IF;
  END IF;
  IF TG_OP IN ('INSERT', 'UPDATE') THEN
    SELECT status INTO st FROM schichtbuch_uebergabe WHERE id = NEW.uebergabe_id;
    IF st = 'ABGESCHLOSSEN' THEN
      RAISE EXCEPTION 'GoBD: abgeschlossene Schichtübergabe kann nicht ergänzt werden';
    END IF;
    RETURN NEW;
  END IF;
  RETURN OLD;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS schichtbuch_version_gobd ON schichtbuch_eintragversion;
CREATE TRIGGER schichtbuch_version_gobd BEFORE INSERT OR UPDATE OR DELETE ON schichtbuch_eintragversion
  FOR EACH ROW EXECUTE FUNCTION schichtbuch_version_gobd();
DROP TRIGGER IF EXISTS schichtbuch_eintrag_gobd ON schichtbuch_eintrag;
CREATE TRIGGER schichtbuch_eintrag_gobd BEFORE UPDATE OR DELETE ON schichtbuch_eintrag
  FOR EACH ROW EXECUTE FUNCTION schichtbuch_eintrag_gobd();
DROP TRIGGER IF EXISTS schichtbuch_verlauf_unveraenderlich ON schichtbuch_verlauf;
CREATE TRIGGER schichtbuch_verlauf_unveraenderlich BEFORE UPDATE OR DELETE ON schichtbuch_verlauf
  FOR EACH ROW EXECUTE FUNCTION schichtbuch_unveraenderlich();
DROP TRIGGER IF EXISTS schichtbuch_lesebestaetigung_unveraenderlich ON schichtbuch_lesebestaetigung;
CREATE TRIGGER schichtbuch_lesebestaetigung_unveraenderlich BEFORE UPDATE OR DELETE ON schichtbuch_lesebestaetigung
  FOR EACH ROW EXECUTE FUNCTION schichtbuch_unveraenderlich();
DROP TRIGGER IF EXISTS schichtbuch_uebernahme_unveraenderlich ON schichtbuch_uebergabebestaetigung;
CREATE TRIGGER schichtbuch_uebernahme_unveraenderlich BEFORE UPDATE OR DELETE ON schichtbuch_uebergabebestaetigung
  FOR EACH ROW EXECUTE FUNCTION schichtbuch_unveraenderlich();
DROP TRIGGER IF EXISTS schichtbuch_uebergabe_gobd ON schichtbuch_uebergabe;
CREATE TRIGGER schichtbuch_uebergabe_gobd BEFORE INSERT OR UPDATE OR DELETE ON schichtbuch_uebergabe
  FOR EACH ROW EXECUTE FUNCTION schichtbuch_uebergabe_gobd();
DROP TRIGGER IF EXISTS schichtbuch_punkt_gobd ON schichtbuch_uebergabepunkt;
CREATE TRIGGER schichtbuch_punkt_gobd BEFORE INSERT OR UPDATE OR DELETE ON schichtbuch_uebergabepunkt
  FOR EACH ROW EXECUTE FUNCTION schichtbuch_punkt_gobd();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS schichtbuch_version_gobd ON schichtbuch_eintragversion;
DROP TRIGGER IF EXISTS schichtbuch_eintrag_gobd ON schichtbuch_eintrag;
DROP TRIGGER IF EXISTS schichtbuch_verlauf_unveraenderlich ON schichtbuch_verlauf;
DROP TRIGGER IF EXISTS schichtbuch_lesebestaetigung_unveraenderlich ON schichtbuch_lesebestaetigung;
DROP TRIGGER IF EXISTS schichtbuch_uebernahme_unveraenderlich ON schichtbuch_uebergabebestaetigung;
DROP TRIGGER IF EXISTS schichtbuch_uebergabe_gobd ON schichtbuch_uebergabe;
DROP TRIGGER IF EXISTS schichtbuch_punkt_gobd ON schichtbuch_uebergabepunkt;
DROP FUNCTION IF EXISTS schichtbuch_version_gobd();
DROP FUNCTION IF EXISTS schichtbuch_eintrag_gobd();
DROP FUNCTION IF EXISTS schichtbuch_unveraenderlich();
DROP FUNCTION IF EXISTS schichtbuch_uebergabe_gobd();
DROP FUNCTION IF EXISTS schichtbuch_punkt_gobd();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("schichtbuch", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
