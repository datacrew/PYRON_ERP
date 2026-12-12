"""GoBD-Schutz auf Datenbankebene (PostgreSQL), P5 E7 Änderungswesen.

* ``eco_stueckliste_gobd`` / ``eco_arbeitsplan_gobd``: freigegebene und verworfene Revisionen (Status
  ``FREIGEGEBEN``/``VERWORFEN``) sind unveränderbar und nicht löschbar.
* ``eco_stklpos_gobd`` / ``eco_arbeitsgang_gobd``: Komponenten bzw. Arbeitsgänge geschützter Revisionen können weder
  angelegt, geändert, gelöscht noch in eine andere Revision verschoben werden.
* ``eco_antrag_gobd``: Änderungsanträge sind nicht löschbar; freigegebene, abgelehnte und zurückgezogene Anträge
  sind unveränderbar. Der Übergang nach „FREIGEGEBEN“ verlangt Entscheidungszeitpunkt und passende
  SHA-256-Prüfsumme des Freigabe-Nachweises.
* ``eco_protokoll_unveraenderlich``: Einträge der Änderungshistorie sind unveränderbar und nicht löschbar.

Erlaubt bleibt nur das automatische Leeren von Benutzer-Verweisen (ON DELETE SET NULL).
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION eco_nur_verweise_geleert(alt jsonb, neu jsonb, spalten text[]) RETURNS boolean AS $$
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

CREATE OR REPLACE FUNCTION eco_revision_gobd() RETURNS trigger AS $$
BEGIN
  IF OLD.status IN ('FREIGEGEBEN', 'VERWORFEN') THEN
    IF TG_OP = 'UPDATE' AND eco_nur_verweise_geleert(to_jsonb(OLD), to_jsonb(NEW), ARRAY['freigegeben_von_id']) THEN
      RETURN NEW;
    END IF;
    RAISE EXCEPTION 'GoBD: % (Erzeugnis-ID %, Revision %) ist % und unveränderbar',
      TG_ARGV[0], OLD.artikel_id, OLD.version, OLD.status;
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION eco_revisionsposition_gobd() RETURNS trigger AS $$
DECLARE
  tabelle text := TG_ARGV[0];
  spalte text := TG_ARGV[1];
  st text;
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') THEN
    EXECUTE format('SELECT status FROM %I WHERE id = $1', tabelle) INTO st USING (to_jsonb(OLD) ->> spalte)::bigint;
    IF st IN ('FREIGEGEBEN', 'VERWORFEN') THEN
      RAISE EXCEPTION 'GoBD: Positionen einer freigegebenen bzw. verworfenen Revision (%) sind unveränderbar', tabelle;
    END IF;
  END IF;
  IF TG_OP IN ('INSERT', 'UPDATE') THEN
    EXECUTE format('SELECT status FROM %I WHERE id = $1', tabelle) INTO st USING (to_jsonb(NEW) ->> spalte)::bigint;
    IF st IN ('FREIGEGEBEN', 'VERWORFEN') THEN
      RAISE EXCEPTION 'GoBD: Positionen einer freigegebenen bzw. verworfenen Revision (%) sind unveränderbar', tabelle;
    END IF;
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION eco_antrag_gobd() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'GoBD: Änderungsantrag % kann nicht gelöscht werden – zurückziehen', OLD.nummer;
  END IF;
  IF OLD.status IN ('FREIGEGEBEN', 'ABGELEHNT', 'ZURUECKGEZOGEN') THEN
    IF eco_nur_verweise_geleert(to_jsonb(OLD), to_jsonb(NEW),
                                ARRAY['beantragt_von_id', 'entschieden_von_id', 'erstellt_von_id']) THEN
      RETURN NEW;
    END IF;
    RAISE EXCEPTION 'GoBD: Änderungsantrag % ist % und unveränderbar', OLD.nummer, OLD.status;
  END IF;
  IF NEW.status = 'FREIGEGEBEN' THEN
    IF NEW.entschieden_am IS NULL OR NEW.nachweis = ''
       OR NEW.nachweis_pruefsumme <> encode(sha256(convert_to(NEW.nachweis, 'UTF8')), 'hex') THEN
      RAISE EXCEPTION 'GoBD: Änderungsantrag % – Freigabe-Nachweis fehlt oder Prüfsumme passt nicht', NEW.nummer;
    END IF;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION eco_unveraenderlich() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND eco_nur_verweise_geleert(to_jsonb(OLD), to_jsonb(NEW), ARRAY['benutzer_id']) THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'GoBD: % ist unveränderbar', TG_ARGV[0];
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS eco_stueckliste_gobd ON stammdaten_stueckliste;
CREATE TRIGGER eco_stueckliste_gobd BEFORE UPDATE OR DELETE ON stammdaten_stueckliste
  FOR EACH ROW EXECUTE FUNCTION eco_revision_gobd('Stückliste');
DROP TRIGGER IF EXISTS eco_arbeitsplan_gobd ON stammdaten_arbeitsplan;
CREATE TRIGGER eco_arbeitsplan_gobd BEFORE UPDATE OR DELETE ON stammdaten_arbeitsplan
  FOR EACH ROW EXECUTE FUNCTION eco_revision_gobd('Arbeitsplan');
DROP TRIGGER IF EXISTS eco_stklpos_gobd ON stammdaten_stuecklistenposition;
CREATE TRIGGER eco_stklpos_gobd BEFORE INSERT OR UPDATE OR DELETE ON stammdaten_stuecklistenposition
  FOR EACH ROW EXECUTE FUNCTION eco_revisionsposition_gobd('stammdaten_stueckliste', 'stueckliste_id');
DROP TRIGGER IF EXISTS eco_arbeitsgang_gobd ON stammdaten_arbeitsgang;
CREATE TRIGGER eco_arbeitsgang_gobd BEFORE INSERT OR UPDATE OR DELETE ON stammdaten_arbeitsgang
  FOR EACH ROW EXECUTE FUNCTION eco_revisionsposition_gobd('stammdaten_arbeitsplan', 'arbeitsplan_id');
DROP TRIGGER IF EXISTS eco_antrag_gobd ON aenderungswesen_aenderungsantrag;
CREATE TRIGGER eco_antrag_gobd BEFORE UPDATE OR DELETE ON aenderungswesen_aenderungsantrag
  FOR EACH ROW EXECUTE FUNCTION eco_antrag_gobd();
DROP TRIGGER IF EXISTS eco_protokoll_unveraenderlich ON aenderungswesen_aenderungsprotokoll;
CREATE TRIGGER eco_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON aenderungswesen_aenderungsprotokoll
  FOR EACH ROW EXECUTE FUNCTION eco_unveraenderlich('Änderungsprotokoll');
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS eco_stueckliste_gobd ON stammdaten_stueckliste;
DROP TRIGGER IF EXISTS eco_arbeitsplan_gobd ON stammdaten_arbeitsplan;
DROP TRIGGER IF EXISTS eco_stklpos_gobd ON stammdaten_stuecklistenposition;
DROP TRIGGER IF EXISTS eco_arbeitsgang_gobd ON stammdaten_arbeitsgang;
DROP TRIGGER IF EXISTS eco_antrag_gobd ON aenderungswesen_aenderungsantrag;
DROP TRIGGER IF EXISTS eco_protokoll_unveraenderlich ON aenderungswesen_aenderungsprotokoll;
DROP FUNCTION IF EXISTS eco_revision_gobd();
DROP FUNCTION IF EXISTS eco_revisionsposition_gobd();
DROP FUNCTION IF EXISTS eco_antrag_gobd();
DROP FUNCTION IF EXISTS eco_unveraenderlich();
DROP FUNCTION IF EXISTS eco_nur_verweise_geleert(jsonb, jsonb, text[]);
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("aenderungswesen", "0001_initial"), ("stammdaten", "0009_revisionen")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
