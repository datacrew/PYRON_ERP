"""GoBD-Schutz auf Datenbankebene (PostgreSQL), P5 E6.

* ``pm_kalibrierung_unveraenderlich``: Kalibriernachweise sind unveränderbar und nicht löschbar; beim Anlegen muss
  der Nachweistext zur SHA-256-Prüfsumme passen.
* ``pm_achtd_gobd``: 8D-Reports sind nicht löschbar (stornieren). Abgeschlossene bzw. stornierte Reports sind
  unveränderbar; der Übergang nach „ABGESCHLOSSEN" verlangt Abschlussdatum, Nachweis und passende Prüfsumme.
* ``pm_empb_gobd``: dasselbe für Erstmusterprüfberichte (Abschluss zusätzlich nur mit Entscheidung).
* ``pm_merkmal_gobd``: EMPB-Merkmale sind nur bei offenem Bericht anleg-, änder- und löschbar.
* ``pm_protokoll_unveraenderlich``: Protokolleinträge sind unveränderbar und nicht löschbar.

Erlaubt bleibt nur das automatische Leeren von Benutzer-Verweisen (ON DELETE SET NULL).
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION pm_nur_verweise_geleert(alt jsonb, neu jsonb, spalten text[]) RETURNS boolean AS $$
DECLARE
  s text;
BEGIN
  IF (alt - spalten) <> (neu - spalten) THEN
    RETURN false;
  END IF;
  FOREACH s IN ARRAY spalten LOOP
    IF (neu -> s) IS DISTINCT FROM (alt -> s) AND (neu -> s) <> 'null'::jsonb THEN
      RETURN false;
    END IF;
  END LOOP;
  RETURN true;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

CREATE OR REPLACE FUNCTION pm_pruefsumme_ok(nachweis text, summe text) RETURNS boolean AS $$
  SELECT nachweis <> '' AND summe = encode(sha256(convert_to(nachweis, 'UTF8')), 'hex');
$$ LANGUAGE sql IMMUTABLE;

CREATE OR REPLACE FUNCTION pm_kalibrierung_unveraenderlich() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NOT pm_pruefsumme_ok(NEW.nachweis, NEW.nachweis_pruefsumme) THEN
      RAISE EXCEPTION 'GoBD: Kalibriernachweis % – Nachweis fehlt oder Prüfsumme passt nicht', NEW.nummer;
    END IF;
    RETURN NEW;
  END IF;
  IF TG_OP = 'UPDATE' AND pm_nur_verweise_geleert(to_jsonb(OLD), to_jsonb(NEW), ARRAY['benutzer_id']) THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'GoBD: Kalibriernachweis % ist unveränderbar', OLD.nummer;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION pm_bericht_gobd() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'GoBD: % % kann nicht gelöscht werden – stornieren', TG_ARGV[0], OLD.nummer;
  END IF;
  IF OLD.status IN ('ABGESCHLOSSEN', 'STORNIERT') THEN
    IF pm_nur_verweise_geleert(to_jsonb(OLD), to_jsonb(NEW), TG_ARGV[1]::text[]) THEN
      RETURN NEW;
    END IF;
    RAISE EXCEPTION 'GoBD: % % ist abgeschlossen (%) und unveränderbar', TG_ARGV[0], OLD.nummer, OLD.status;
  END IF;
  IF NEW.status = 'ABGESCHLOSSEN' THEN
    IF NEW.abgeschlossen_am IS NULL OR NOT pm_pruefsumme_ok(NEW.nachweis, NEW.nachweis_pruefsumme) THEN
      RAISE EXCEPTION 'GoBD: % % – Nachweis fehlt oder Prüfsumme passt nicht', TG_ARGV[0], NEW.nummer;
    END IF;
    IF TG_TABLE_NAME = 'pruefmittel_erstmusterbericht' AND (to_jsonb(NEW) ->> 'entscheidung') = '' THEN
      RAISE EXCEPTION 'GoBD: % % – Abschluss nur mit Entscheidung', TG_ARGV[0], NEW.nummer;
    END IF;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION pm_merkmal_gobd() RETURNS trigger AS $$
DECLARE
  st text;
  bid bigint;
BEGIN
  IF TG_OP = 'DELETE' THEN bid := OLD.bericht_id; ELSE bid := NEW.bericht_id; END IF;
  SELECT status INTO st FROM pruefmittel_erstmusterbericht WHERE id = bid;
  IF st IS DISTINCT FROM 'OFFEN' THEN
    RAISE EXCEPTION 'GoBD: Merkmale nur bei offenem Erstmusterprüfbericht änderbar';
  END IF;
  IF TG_OP = 'UPDATE' AND NEW.bericht_id <> OLD.bericht_id THEN
    RAISE EXCEPTION 'GoBD: Merkmal kann nicht in einen anderen Bericht verschoben werden';
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION pm_unveraenderlich() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND pm_nur_verweise_geleert(to_jsonb(OLD), to_jsonb(NEW), ARRAY['benutzer_id']) THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'GoBD: % ist unveränderbar', TG_ARGV[0];
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS pm_kalibrierung_unveraenderlich ON pruefmittel_kalibrierung;
CREATE TRIGGER pm_kalibrierung_unveraenderlich BEFORE INSERT OR UPDATE OR DELETE ON pruefmittel_kalibrierung
  FOR EACH ROW EXECUTE FUNCTION pm_kalibrierung_unveraenderlich();
DROP TRIGGER IF EXISTS pm_achtd_gobd ON pruefmittel_achtdreport;
CREATE TRIGGER pm_achtd_gobd BEFORE UPDATE OR DELETE ON pruefmittel_achtdreport
  FOR EACH ROW EXECUTE FUNCTION pm_bericht_gobd('8D-Report', '{teamleiter_id,abgeschlossen_von_id,erstellt_von_id}');
DROP TRIGGER IF EXISTS pm_empb_gobd ON pruefmittel_erstmusterbericht;
CREATE TRIGGER pm_empb_gobd BEFORE UPDATE OR DELETE ON pruefmittel_erstmusterbericht
  FOR EACH ROW EXECUTE FUNCTION pm_bericht_gobd('Erstmusterprüfbericht', '{pruefer_id,abgeschlossen_von_id,erstellt_von_id}');
DROP TRIGGER IF EXISTS pm_merkmal_gobd ON pruefmittel_empbmerkmal;
CREATE TRIGGER pm_merkmal_gobd BEFORE INSERT OR UPDATE OR DELETE ON pruefmittel_empbmerkmal
  FOR EACH ROW EXECUTE FUNCTION pm_merkmal_gobd();
DROP TRIGGER IF EXISTS pm_protokoll_unveraenderlich ON pruefmittel_pmprotokoll;
CREATE TRIGGER pm_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON pruefmittel_pmprotokoll
  FOR EACH ROW EXECUTE FUNCTION pm_unveraenderlich('Prüfmittel-/QS-Protokoll');
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS pm_kalibrierung_unveraenderlich ON pruefmittel_kalibrierung;
DROP TRIGGER IF EXISTS pm_achtd_gobd ON pruefmittel_achtdreport;
DROP TRIGGER IF EXISTS pm_empb_gobd ON pruefmittel_erstmusterbericht;
DROP TRIGGER IF EXISTS pm_merkmal_gobd ON pruefmittel_empbmerkmal;
DROP TRIGGER IF EXISTS pm_protokoll_unveraenderlich ON pruefmittel_pmprotokoll;
DROP FUNCTION IF EXISTS pm_kalibrierung_unveraenderlich();
DROP FUNCTION IF EXISTS pm_bericht_gobd();
DROP FUNCTION IF EXISTS pm_merkmal_gobd();
DROP FUNCTION IF EXISTS pm_unveraenderlich();
DROP FUNCTION IF EXISTS pm_pruefsumme_ok(text, text);
DROP FUNCTION IF EXISTS pm_nur_verweise_geleert(jsonb, jsonb, text[]);
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("pruefmittel", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
