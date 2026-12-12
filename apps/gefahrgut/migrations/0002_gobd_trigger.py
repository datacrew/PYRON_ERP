"""GoBD-Schutz auf Datenbankebene (PostgreSQL), P5 E4.

* ``gg_sdb_unveraenderlich``: Erfasste Versionen eines Sicherheitsdatenblatts sind weder änderbar noch löschbar
  (neue Fassung = neue Version). Die Datei selbst liegt revisionssicher archiviert im DMS.
* ``gg_papier_gobd``: Ein Beförderungspapier wird nur mit passender SHA-256-Prüfsumme des Inhalts und PDF-Prüfsumme
  angelegt. Danach ist ausschließlich der Übergang „Archiviert" → „Storniert" mit Stornogrund und -zeitpunkt
  erlaubt; Löschen ist nie möglich.
* ``gg_protokoll_unveraenderlich``: Protokolleinträge sind unveränderbar und nicht löschbar.

Erlaubt bleibt nur das automatische Leeren von Benutzerverweisen (ON DELETE SET NULL).
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION gg_nur_verweise_geleert(alt jsonb, neu jsonb, spalten text[]) RETURNS boolean AS $$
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

CREATE OR REPLACE FUNCTION gg_unveraenderlich() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND gg_nur_verweise_geleert(to_jsonb(OLD), to_jsonb(NEW), ARRAY[TG_ARGV[1]]) THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'GoBD: % ist unveränderbar', TG_ARGV[0];
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION gg_papier_gobd() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.status <> 'ARCHIVIERT' OR NEW.inhalt = '' OR NEW.pdf_sha256 !~ '^[0-9a-f]{64}$'
       OR NEW.inhalt_sha256 <> encode(sha256(convert_to(NEW.inhalt, 'UTF8')), 'hex') THEN
      RAISE EXCEPTION 'GoBD: Beförderungspapier % – Inhalt/Prüfsumme ungültig', NEW.nummer;
    END IF;
    RETURN NEW;
  END IF;
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'GoBD: Beförderungspapier % kann nicht gelöscht werden – stornieren', OLD.nummer;
  END IF;
  IF gg_nur_verweise_geleert(to_jsonb(OLD), to_jsonb(NEW), ARRAY['erstellt_von_id', 'storniert_von_id']) THEN
    RETURN NEW;
  END IF;
  IF OLD.status = 'ARCHIVIERT' AND NEW.status = 'STORNIERT' AND NEW.storno_grund <> ''
     AND NEW.storniert_am IS NOT NULL
     AND (to_jsonb(OLD) - ARRAY['status', 'storno_grund', 'storniert_am', 'storniert_von_id', 'erstellt_von_id'])
       = (to_jsonb(NEW) - ARRAY['status', 'storno_grund', 'storniert_am', 'storniert_von_id', 'erstellt_von_id'])
  THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'GoBD: Beförderungspapier % ist festgeschrieben (nur Storno möglich)', OLD.nummer;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS gg_sdb_unveraenderlich ON gefahrgut_sicherheitsdatenblatt;
CREATE TRIGGER gg_sdb_unveraenderlich BEFORE UPDATE OR DELETE ON gefahrgut_sicherheitsdatenblatt
  FOR EACH ROW EXECUTE FUNCTION gg_unveraenderlich('Sicherheitsdatenblatt-Version', 'erstellt_von_id');
DROP TRIGGER IF EXISTS gg_papier_gobd ON gefahrgut_befoerderungspapier;
CREATE TRIGGER gg_papier_gobd BEFORE INSERT OR UPDATE OR DELETE ON gefahrgut_befoerderungspapier
  FOR EACH ROW EXECUTE FUNCTION gg_papier_gobd();
DROP TRIGGER IF EXISTS gg_protokoll_unveraenderlich ON gefahrgut_ggprotokoll;
CREATE TRIGGER gg_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON gefahrgut_ggprotokoll
  FOR EACH ROW EXECUTE FUNCTION gg_unveraenderlich('Gefahrgutprotokoll', 'benutzer_id');
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS gg_sdb_unveraenderlich ON gefahrgut_sicherheitsdatenblatt;
DROP TRIGGER IF EXISTS gg_papier_gobd ON gefahrgut_befoerderungspapier;
DROP TRIGGER IF EXISTS gg_protokoll_unveraenderlich ON gefahrgut_ggprotokoll;
DROP FUNCTION IF EXISTS gg_papier_gobd();
DROP FUNCTION IF EXISTS gg_unveraenderlich();
DROP FUNCTION IF EXISTS gg_nur_verweise_geleert(jsonb, jsonb, text[]);
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("gefahrgut", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
