"""Schutz der Personaldaten auf Datenbankebene (PostgreSQL), P6 C1 – zusätzlich zur Prüfung im Modell/Service.

* ``personal_vertragsstand_gobd``: Freigegebene Vertragsstände sind weder änderbar noch löschbar. Bei der Freigabe
  müssen Vorgangsnummer und SHA-256-Prüfsumme vorhanden sein und zu den fachlichen Feldern passen (gleiche Berechnung
  wie ``services.pruefsumme_stand``). Korrekturen sind nur als neuer Stand möglich.
* ``personal_protokoll_unveraenderlich``: Das Änderungsprotokoll ist eine reine Anfügetabelle.
* ``personal_unterlage_gobd``: Datei, Prüfsumme, Nummer, Akte, Kategorie und Titel einer Personalunterlage sind
  unveränderlich; die Aufbewahrungsfrist kann nicht in die Vergangenheit gesetzt werden; gelöscht werden kann eine
  Unterlage erst nach Ablauf ihrer Aufbewahrungsfrist (leer = unbefristet = nie).
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION personal_vertragsstand_gobd() RETURNS trigger AS $$
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') AND OLD.status = 'FREIGEGEBEN' THEN
    RAISE EXCEPTION 'GoBD: freigegebener Vertragsstand % ist unveränderlich – Korrektur nur als neuer Stand', OLD.nummer;
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  IF NEW.status = 'FREIGEGEBEN' AND (NEW.nummer IS NULL OR NEW.pruefsumme <> encode(sha256(convert_to(concat_ws(chr(31),
       NEW.akte_id::text, NEW.nummer, to_char(NEW.gueltig_ab, 'YYYY-MM-DD'), NEW.art, NEW.quelle, NEW.quelle_text,
       NEW.beschaeftigungsart, to_char(NEW.eintritt, 'YYYY-MM-DD'), coalesce(to_char(NEW.austritt, 'YYYY-MM-DD'), ''),
       coalesce(to_char(NEW.befristet_bis, 'YYYY-MM-DD'), ''), coalesce(to_char(NEW.probezeit_bis, 'YYYY-MM-DD'), ''),
       NEW.wochenstunden::text, coalesce(NEW.arbeitszeitmodell_id::text, ''), coalesce(NEW.team_id::text, ''),
       coalesce(NEW.kostenstelle_id::text, ''), NEW.taetigkeit, coalesce(NEW.lohngruppe_id::text, ''), NEW.entgeltart,
       coalesce(NEW.stundenlohn::text, ''), coalesce(NEW.monatsgehalt::text, ''), NEW.mindestlohn_begruendung,
       NEW.bemerkung, coalesce(NEW.korrektur_von_id::text, ''), coalesce(NEW.erstellt_von_id::text, ''),
       coalesce(NEW.freigegeben_von_id::text, '')), 'UTF8')), 'hex')) THEN
    RAISE EXCEPTION 'GoBD: Vertragsstand – Nummer fehlt oder Prüfsumme passt nicht zum Inhalt';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION personal_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'Personal: Protokolleinträge (%) sind unveränderlich', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION personal_unterlage_gobd() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.aufbewahren_bis IS NULL OR OLD.aufbewahren_bis >= current_date THEN
      RAISE EXCEPTION 'Personalunterlage % ist bis zum Ablauf der Aufbewahrungsfrist nicht löschbar', OLD.nummer;
    END IF;
    RETURN OLD;
  END IF;
  IF length(NEW.sha256) <> 64 OR NEW.nummer = '' THEN
    RAISE EXCEPTION 'Personalunterlage: Nummer oder SHA-256 fehlt';
  END IF;
  IF TG_OP = 'UPDATE' THEN
    IF NEW.akte_id <> OLD.akte_id OR NEW.nummer <> OLD.nummer OR NEW.kategorie <> OLD.kategorie
       OR NEW.titel <> OLD.titel OR NEW.datei <> OLD.datei OR NEW.dateiname <> OLD.dateiname
       OR NEW.sha256 <> OLD.sha256 OR NEW.groesse <> OLD.groesse OR NEW.hochgeladen_am <> OLD.hochgeladen_am
       OR NEW.hochgeladen_von_id IS DISTINCT FROM OLD.hochgeladen_von_id THEN
      RAISE EXCEPTION 'Personalunterlage %: Datei und Kopfdaten sind unveränderlich', OLD.nummer;
    END IF;
    IF NEW.aufbewahren_bis IS DISTINCT FROM OLD.aufbewahren_bis AND NEW.aufbewahren_bis < current_date THEN
      RAISE EXCEPTION 'Personalunterlage %: Aufbewahrungsfrist darf nicht in die Vergangenheit gesetzt werden', OLD.nummer;
    END IF;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS personal_vertragsstand_gobd ON personal_vertragsstand;
CREATE TRIGGER personal_vertragsstand_gobd BEFORE INSERT OR UPDATE OR DELETE ON personal_vertragsstand
  FOR EACH ROW EXECUTE FUNCTION personal_vertragsstand_gobd();
DROP TRIGGER IF EXISTS personal_protokoll_unveraenderlich ON personal_personalprotokoll;
CREATE TRIGGER personal_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON personal_personalprotokoll
  FOR EACH ROW EXECUTE FUNCTION personal_unveraenderlich();
DROP TRIGGER IF EXISTS personal_unterlage_gobd ON personal_personalunterlage;
CREATE TRIGGER personal_unterlage_gobd BEFORE INSERT OR UPDATE OR DELETE ON personal_personalunterlage
  FOR EACH ROW EXECUTE FUNCTION personal_unterlage_gobd();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS personal_vertragsstand_gobd ON personal_vertragsstand;
DROP TRIGGER IF EXISTS personal_protokoll_unveraenderlich ON personal_personalprotokoll;
DROP TRIGGER IF EXISTS personal_unterlage_gobd ON personal_personalunterlage;
DROP FUNCTION IF EXISTS personal_vertragsstand_gobd();
DROP FUNCTION IF EXISTS personal_unveraenderlich();
DROP FUNCTION IF EXISTS personal_unterlage_gobd();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("personal", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
