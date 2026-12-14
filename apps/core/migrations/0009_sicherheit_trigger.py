"""GoBD-/Sicherheitsschutz auf Datenbankebene (PostgreSQL), P5 E10 Zwei-Faktor-Anmeldung & Passwortrichtlinie.

* ``core_sicherheitsprotokoll_unveraenderlich``: Einträge des Sicherheitsprotokolls sind unveränderbar und nicht
  löschbar (append-only). Erlaubt ist nur das automatische Leeren der Benutzer-Verweise (ON DELETE SET NULL), der
  Benutzername bleibt als Text erhalten. Die Hash-Kette (``vorgaenger_hash``/``hash``) prüft ``erp_pruefen``.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION core_sicherheitsprotokoll_unveraenderlich() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'UPDATE'
     AND (to_jsonb(OLD) - ARRAY['benutzer_id', 'ausgefuehrt_von_id'])
         = (to_jsonb(NEW) - ARRAY['benutzer_id', 'ausgefuehrt_von_id'])
     AND (NEW.benutzer_id IS NULL OR NEW.benutzer_id IS NOT DISTINCT FROM OLD.benutzer_id)
     AND (NEW.ausgefuehrt_von_id IS NULL OR NEW.ausgefuehrt_von_id IS NOT DISTINCT FROM OLD.ausgefuehrt_von_id) THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'GoBD: Das Sicherheitsprotokoll ist unveränderbar';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS core_sicherheitsprotokoll_unveraenderlich ON core_sicherheitsprotokoll;
CREATE TRIGGER core_sicherheitsprotokoll_unveraenderlich BEFORE UPDATE OR DELETE ON core_sicherheitsprotokoll
  FOR EACH ROW EXECUTE FUNCTION core_sicherheitsprotokoll_unveraenderlich();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS core_sicherheitsprotokoll_unveraenderlich ON core_sicherheitsprotokoll;
DROP FUNCTION IF EXISTS core_sicherheitsprotokoll_unveraenderlich();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("core", "0008_sicherheit")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
