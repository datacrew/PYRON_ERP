"""Schutz der Qualifikationsdaten auf Datenbankebene (PostgreSQL), P6 C2 – zusätzlich zur Prüfung im Service.

* ``qualifikationen_nachweis_gobd``: Freigegebene Nachweise sind weder änderbar noch löschbar. Bei der Freigabe
  müssen Nummer und SHA-256-Prüfsumme vorhanden sein und zu den fachlichen Feldern passen (gleiche Berechnung wie
  ``services.pruefsumme_nachweis``). Korrektur und Widerruf sind nur als neuer Nachweis möglich.
* ``qualifikationen_schulung_gobd``: Durchgeführte oder abgesagte Schulungen sind weder änderbar noch löschbar.
* ``qualifikationen_teilnahme_gobd``: Die Teilnehmerliste einer durchgeführten oder abgesagten Schulung ist
  unveränderlich (kein Hinzufügen, Ändern oder Entfernen).
* ``qualifikationen_protokoll_unveraenderlich``: Das Qualifikationsprotokoll ist eine reine Anfügetabelle.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION qualifikationen_nachweis_gobd() RETURNS trigger AS $$
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') AND OLD.status = 'FREIGEGEBEN' THEN
    RAISE EXCEPTION 'GoBD: freigegebener Qualifikationsnachweis % ist unveränderlich – Korrektur oder Widerruf nur als neuer Nachweis', OLD.nummer;
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  IF NEW.status = 'FREIGEGEBEN' AND (NEW.nummer IS NULL OR NEW.pruefsumme <> encode(sha256(convert_to(concat_ws(chr(31),
       NEW.mitarbeiter_id::text, NEW.qualifikation_id::text, NEW.nummer, NEW.art, NEW.quelle, NEW.quelle_text,
       coalesce(NEW.schulung_id::text, ''), to_char(NEW.erworben_am, 'YYYY-MM-DD'), to_char(NEW.gueltig_ab, 'YYYY-MM-DD'),
       coalesce(to_char(NEW.gueltig_bis, 'YYYY-MM-DD'), ''), NEW.bemerkung, coalesce(NEW.korrektur_von_id::text, ''),
       NEW.sha256, coalesce(NEW.erstellt_von_id::text, ''), coalesce(NEW.freigegeben_von_id::text, '')), 'UTF8')), 'hex')) THEN
    RAISE EXCEPTION 'GoBD: Qualifikationsnachweis – Nummer fehlt oder Prüfsumme passt nicht zum Inhalt';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION qualifikationen_schulung_gobd() RETURNS trigger AS $$
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') AND OLD.status <> 'GEPLANT' THEN
    RAISE EXCEPTION 'Schulung % ist abgeschlossen bzw. abgesagt und unveränderlich', OLD.nummer;
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  IF NEW.nummer = '' THEN
    RAISE EXCEPTION 'Schulung: Nummer fehlt';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION qualifikationen_teilnahme_gobd() RETURNS trigger AS $$
DECLARE
  st varchar;
BEGIN
  SELECT status INTO st FROM qualifikationen_schulung
   WHERE id = CASE WHEN TG_OP = 'DELETE' THEN OLD.schulung_id ELSE NEW.schulung_id END;
  IF st IS NOT NULL AND st <> 'GEPLANT' THEN
    RAISE EXCEPTION 'Die Teilnehmerliste einer abgeschlossenen oder abgesagten Schulung ist unveränderlich';
  END IF;
  IF TG_OP = 'UPDATE' AND NEW.schulung_id <> OLD.schulung_id THEN
    RAISE EXCEPTION 'Teilnahmen können nicht in eine andere Schulung verschoben werden';
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION qualifikationen_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'Qualifikationen: Protokolleinträge (%) sind unveränderlich', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS qualifikationen_nachweis_gobd ON qualifikationen_nachweis;
CREATE TRIGGER qualifikationen_nachweis_gobd BEFORE INSERT OR UPDATE OR DELETE ON qualifikationen_nachweis
  FOR EACH ROW EXECUTE FUNCTION qualifikationen_nachweis_gobd();
DROP TRIGGER IF EXISTS qualifikationen_schulung_gobd ON qualifikationen_schulung;
CREATE TRIGGER qualifikationen_schulung_gobd BEFORE INSERT OR UPDATE OR DELETE ON qualifikationen_schulung
  FOR EACH ROW EXECUTE FUNCTION qualifikationen_schulung_gobd();
DROP TRIGGER IF EXISTS qualifikationen_teilnahme_gobd ON qualifikationen_teilnahme;
CREATE TRIGGER qualifikationen_teilnahme_gobd BEFORE INSERT OR UPDATE OR DELETE ON qualifikationen_teilnahme
  FOR EACH ROW EXECUTE FUNCTION qualifikationen_teilnahme_gobd();
DROP TRIGGER IF EXISTS qualifikationen_protokoll_unveraenderlich ON qualifikationen_qualifikationsprotokoll;
CREATE TRIGGER qualifikationen_protokoll_unveraenderlich BEFORE UPDATE OR DELETE
  ON qualifikationen_qualifikationsprotokoll FOR EACH ROW EXECUTE FUNCTION qualifikationen_unveraenderlich();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS qualifikationen_nachweis_gobd ON qualifikationen_nachweis;
DROP TRIGGER IF EXISTS qualifikationen_schulung_gobd ON qualifikationen_schulung;
DROP TRIGGER IF EXISTS qualifikationen_teilnahme_gobd ON qualifikationen_teilnahme;
DROP TRIGGER IF EXISTS qualifikationen_protokoll_unveraenderlich ON qualifikationen_qualifikationsprotokoll;
DROP FUNCTION IF EXISTS qualifikationen_nachweis_gobd();
DROP FUNCTION IF EXISTS qualifikationen_schulung_gobd();
DROP FUNCTION IF EXISTS qualifikationen_teilnahme_gobd();
DROP FUNCTION IF EXISTS qualifikationen_unveraenderlich();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("qualifikationen", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
