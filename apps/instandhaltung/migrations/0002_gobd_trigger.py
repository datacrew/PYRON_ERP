"""GoBD-Schutz auf Datenbankebene (PostgreSQL), P5 E3.

* ``ih_auftrag_gobd``: Ein erledigter oder stornierter Wartungsauftrag (Wartungsnachweis) ist weder änderbar noch
  löschbar. Der Übergang nach „ERLEDIGT" verlangt Erledigungsdatum, Nachweistext und eine passende SHA-256-Prüfsumme.
  Gelöscht werden kann höchstens ein offener Auftrag (in der Praxis verhindert das Protokoll auch das).
* ``ih_entnahme_unveraenderlich``: Ersatzteilentnahmen sind unveränderbar und nur an offenen Aufträgen erfassbar;
  Korrektur ausschließlich als Rückgabe (Gegenbuchung im Lagerjournal).
* ``ih_zaehlerstand_unveraenderlich``: Zählerablesungen sind unveränderbar und nicht löschbar.
* ``ih_protokoll_unveraenderlich``: Protokolleinträge sind unveränderbar und nicht löschbar.

Erlaubt bleibt nur das automatische Leeren von Benutzer-/Ausfallzeit-Verweisen (ON DELETE SET NULL), damit ein
Benutzer bzw. eine Ausfallzeit gelöscht werden kann, ohne dass sich sonst etwas am Nachweis ändert.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION ih_nur_verweise_geleert(alt jsonb, neu jsonb, spalten text[]) RETURNS boolean AS $$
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

CREATE OR REPLACE FUNCTION ih_auftrag_gobd() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.status <> 'OFFEN' THEN
      RAISE EXCEPTION 'GoBD: Wartungsauftrag % (Status %) kann nicht gelöscht werden – stornieren', OLD.nummer, OLD.status;
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.status IN ('ERLEDIGT', 'STORNIERT') THEN
    IF ih_nur_verweise_geleert(to_jsonb(OLD), to_jsonb(NEW),
        ARRAY['ausfallzeit_id', 'erledigt_von_id', 'erstellt_von_id', 'zustaendig_id']) THEN
      RETURN NEW;
    END IF;
    RAISE EXCEPTION 'GoBD: Wartungsauftrag % ist abgeschlossen (%) und unveränderbar', OLD.nummer, OLD.status;
  END IF;
  IF NEW.status = 'ERLEDIGT' THEN
    IF NEW.erledigt_am IS NULL OR NEW.nachweis = ''
       OR NEW.nachweis_pruefsumme <> encode(sha256(convert_to(NEW.nachweis, 'UTF8')), 'hex') THEN
      RAISE EXCEPTION 'GoBD: Wartungsauftrag % – Nachweis fehlt oder Prüfsumme passt nicht', NEW.nummer;
    END IF;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ih_entnahme_unveraenderlich() RETURNS trigger AS $$
DECLARE
  st text;
BEGIN
  IF TG_OP = 'INSERT' THEN
    SELECT status INTO st FROM instandhaltung_wartungsauftrag WHERE id = NEW.auftrag_id;
    IF st NOT IN ('OFFEN', 'GEPLANT', 'IN_ARBEIT') THEN
      RAISE EXCEPTION 'GoBD: Ersatzteile nur an offenen Wartungsaufträgen buchen';
    END IF;
    RETURN NEW;
  END IF;
  IF TG_OP = 'UPDATE' AND ih_nur_verweise_geleert(to_jsonb(OLD), to_jsonb(NEW), ARRAY['benutzer_id']) THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'GoBD: Ersatzteilentnahmen sind unveränderbar (Korrektur nur als Rückgabe)';
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ih_unveraenderlich() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND ih_nur_verweise_geleert(to_jsonb(OLD), to_jsonb(NEW), ARRAY['benutzer_id']) THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'GoBD: % ist unveränderbar', TG_ARGV[0];
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS ih_auftrag_gobd ON instandhaltung_wartungsauftrag;
CREATE TRIGGER ih_auftrag_gobd BEFORE UPDATE OR DELETE ON instandhaltung_wartungsauftrag
  FOR EACH ROW EXECUTE FUNCTION ih_auftrag_gobd();
DROP TRIGGER IF EXISTS ih_entnahme_unveraenderlich ON instandhaltung_ersatzteilentnahme;
CREATE TRIGGER ih_entnahme_unveraenderlich BEFORE INSERT OR UPDATE OR DELETE ON instandhaltung_ersatzteilentnahme
  FOR EACH ROW EXECUTE FUNCTION ih_entnahme_unveraenderlich();
DROP TRIGGER IF EXISTS ih_zaehlerstand_unveraenderlich ON instandhaltung_zaehlerstand;
CREATE TRIGGER ih_zaehlerstand_unveraenderlich BEFORE UPDATE OR DELETE ON instandhaltung_zaehlerstand
  FOR EACH ROW EXECUTE FUNCTION ih_unveraenderlich('Zählerstand');
DROP TRIGGER IF EXISTS ih_protokoll_unveraenderlich ON instandhaltung_ihprotokoll;
CREATE TRIGGER ih_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON instandhaltung_ihprotokoll
  FOR EACH ROW EXECUTE FUNCTION ih_unveraenderlich('Instandhaltungsprotokoll');
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS ih_auftrag_gobd ON instandhaltung_wartungsauftrag;
DROP TRIGGER IF EXISTS ih_entnahme_unveraenderlich ON instandhaltung_ersatzteilentnahme;
DROP TRIGGER IF EXISTS ih_zaehlerstand_unveraenderlich ON instandhaltung_zaehlerstand;
DROP TRIGGER IF EXISTS ih_protokoll_unveraenderlich ON instandhaltung_ihprotokoll;
DROP FUNCTION IF EXISTS ih_auftrag_gobd();
DROP FUNCTION IF EXISTS ih_entnahme_unveraenderlich();
DROP FUNCTION IF EXISTS ih_unveraenderlich();
DROP FUNCTION IF EXISTS ih_nur_verweise_geleert(jsonb, jsonb, text[]);
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("instandhaltung", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
