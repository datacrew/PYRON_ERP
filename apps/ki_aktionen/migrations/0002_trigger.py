"""Schutz der KI-Vorschläge und des Aktionsprotokolls auf Datenbankebene (PostgreSQL), P6 B4.

* ``kia_protokoll_unveraenderlich``: Das KI-Aktionsprotokoll ist nur fortschreibbar (kein UPDATE, kein DELETE).
* ``kia_vorschlag_schutz``: Vorschläge sind nicht löschbar. Nummer, Art, Ersteller, Eingabe (Bezüge und Text) und die
  KI-Herkunft sind immer unveränderlich. Erlaubte Statuswechsel: Entwurf → zur Freigabe/verworfen, zur Freigabe →
  freigegeben/ausgeführt/abgelehnt/verworfen. Ab der Einreichung ist der Inhalt (Titel, Vorschlag, Prüfsumme)
  eingefroren; abgeschlossene Vorschläge sind vollständig unveränderlich.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION kia_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'KI-Aktionen: % ist unveränderlich', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION kia_vorschlag_schutz() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'KI-Aktionen: Vorschläge können nicht gelöscht werden (verwerfen statt löschen)';
  END IF;
  IF OLD.status IN ('FREIGEGEBEN', 'AUSGEFUEHRT', 'ABGELEHNT', 'VERWORFEN') THEN
    RAISE EXCEPTION 'KI-Aktionen: abgeschlossene Vorschläge sind unveränderlich';
  END IF;
  IF ROW(NEW.nummer, NEW.art, NEW.erstellt_von_id, NEW.erstellt_am, NEW.eingabe::text, NEW.eingabe_text,
         NEW.ki_genutzt, NEW.ki_protokoll_id, NEW.anbieter_name, NEW.hinweise::text)
     IS DISTINCT FROM
     ROW(OLD.nummer, OLD.art, OLD.erstellt_von_id, OLD.erstellt_am, OLD.eingabe::text, OLD.eingabe_text,
         OLD.ki_genutzt, OLD.ki_protokoll_id, OLD.anbieter_name, OLD.hinweise::text) THEN
    RAISE EXCEPTION 'KI-Aktionen: Nummer, Art, Ersteller, Eingabe und KI-Herkunft sind unveränderlich';
  END IF;
  IF OLD.status = 'ENTWURF' AND NEW.status NOT IN ('ENTWURF', 'ZUR_FREIGABE', 'VERWORFEN') THEN
    RAISE EXCEPTION 'KI-Aktionen: ein Entwurf muss zuerst eingereicht werden';
  END IF;
  IF OLD.status = 'ZUR_FREIGABE' THEN
    IF NEW.status = 'ENTWURF' THEN
      RAISE EXCEPTION 'KI-Aktionen: eingereichte Vorschläge können nicht zurück in den Entwurf';
    END IF;
    IF ROW(NEW.titel, NEW.vorschlag::text, NEW.inhalt_sha256, NEW.eingereicht_am)
       IS DISTINCT FROM ROW(OLD.titel, OLD.vorschlag::text, OLD.inhalt_sha256, OLD.eingereicht_am) THEN
      RAISE EXCEPTION 'KI-Aktionen: der Inhalt eingereichter Vorschläge ist eingefroren';
    END IF;
  END IF;
  IF NEW.status <> 'ENTWURF' AND NEW.status <> 'VERWORFEN' AND btrim(NEW.inhalt_sha256) = '' THEN
    RAISE EXCEPTION 'KI-Aktionen: eingereichte Vorschläge brauchen eine Prüfsumme';
  END IF;
  IF NEW.status IN ('FREIGEGEBEN', 'AUSGEFUEHRT', 'ABGELEHNT')
     AND (NEW.entschieden_von_id IS NULL OR NEW.entschieden_am IS NULL) THEN
    RAISE EXCEPTION 'KI-Aktionen: eine Entscheidung braucht Person und Zeitpunkt';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS kia_protokoll_unveraenderlich ON ki_aktionen_kiaktionsprotokoll;
CREATE TRIGGER kia_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON ki_aktionen_kiaktionsprotokoll
  FOR EACH ROW EXECUTE FUNCTION kia_unveraenderlich();
DROP TRIGGER IF EXISTS kia_vorschlag_schutz ON ki_aktionen_kivorschlag;
CREATE TRIGGER kia_vorschlag_schutz BEFORE UPDATE OR DELETE ON ki_aktionen_kivorschlag
  FOR EACH ROW EXECUTE FUNCTION kia_vorschlag_schutz();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS kia_protokoll_unveraenderlich ON ki_aktionen_kiaktionsprotokoll;
DROP TRIGGER IF EXISTS kia_vorschlag_schutz ON ki_aktionen_kivorschlag;
DROP FUNCTION IF EXISTS kia_unveraenderlich();
DROP FUNCTION IF EXISTS kia_vorschlag_schutz();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("ki_aktionen", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
