"""GoBD-Schutz auf Datenbankebene (PostgreSQL), P5 E8 Kunden-/Lieferantenportal.

* ``portal_protokoll_unveraenderlich``: Einträge des Portal-Zugriffsprotokolls sind unveränderbar und nicht
  löschbar (append-only).
* ``portal_lb_gobd``: Lieferantenbestätigungen sind nicht löschbar; der Inhalt der Rückmeldung (Bestellung,
  Portalbenutzer, Nummer, Art, Termine, Auftragsnummer, Bemerkung, Eingang) ist unveränderbar. Erlaubt ist nur der
  einmalige Übergang NEU → ÜBERNOMMEN/VERWORFEN mit Bearbeitungsvermerk; entschiedene Bestätigungen sind danach
  insgesamt unveränderbar.
* ``portal_benutzer_kein_loeschen``: Portalbenutzer können nicht gelöscht werden (nur deaktiviert) – das
  Zugriffsprotokoll verweist dauerhaft auf sie.

Erlaubt bleibt nur das automatische Leeren von Benutzer-Verweisen (ON DELETE SET NULL).
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION portal_nur_verweise_geleert(alt jsonb, neu jsonb, spalten text[]) RETURNS boolean AS $$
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

CREATE OR REPLACE FUNCTION portal_protokoll_unveraenderlich() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND portal_nur_verweise_geleert(to_jsonb(OLD), to_jsonb(NEW), ARRAY['benutzer_id']) THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'GoBD: Das Portal-Zugriffsprotokoll ist unveränderbar';
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION portal_lb_gobd() RETURNS trigger AS $$
DECLARE
  inhalt text[] := ARRAY['nummer', 'bestellung_id', 'portal_benutzer_id', 'art', 'liefertermin',
                         'auftragsnummer_lieferant', 'bemerkung', 'positionen', 'erstellt_am'];
  k text;
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'GoBD: Lieferantenbestätigung % kann nicht gelöscht werden', OLD.nummer;
  END IF;
  IF OLD.status <> 'NEU' THEN
    IF portal_nur_verweise_geleert(to_jsonb(OLD), to_jsonb(NEW), ARRAY['bearbeitet_von_id']) THEN
      RETURN NEW;
    END IF;
    RAISE EXCEPTION 'GoBD: Lieferantenbestätigung % ist % und unveränderbar', OLD.nummer, OLD.status;
  END IF;
  FOREACH k IN ARRAY inhalt LOOP
    IF (to_jsonb(NEW) -> k) IS DISTINCT FROM (to_jsonb(OLD) -> k) THEN
      RAISE EXCEPTION 'GoBD: Inhalt der Lieferantenbestätigung % (%) ist unveränderbar', OLD.nummer, k;
    END IF;
  END LOOP;
  IF NEW.status <> 'NEU' AND (NEW.bearbeitet_am IS NULL OR NEW.bearbeitung_text = '') THEN
    RAISE EXCEPTION 'GoBD: Lieferantenbestätigung % – Entscheidung ohne Zeitpunkt bzw. Vermerk', OLD.nummer;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION portal_benutzer_kein_loeschen() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'GoBD: Portalbenutzer % kann nicht gelöscht werden – bitte deaktivieren', OLD.email;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS portal_protokoll_unveraenderlich ON portale_portalprotokoll;
CREATE TRIGGER portal_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON portale_portalprotokoll
  FOR EACH ROW EXECUTE FUNCTION portal_protokoll_unveraenderlich();
DROP TRIGGER IF EXISTS portal_lb_gobd ON portale_lieferantenbestaetigung;
CREATE TRIGGER portal_lb_gobd BEFORE UPDATE OR DELETE ON portale_lieferantenbestaetigung
  FOR EACH ROW EXECUTE FUNCTION portal_lb_gobd();
DROP TRIGGER IF EXISTS portal_benutzer_kein_loeschen ON portale_portalbenutzer;
CREATE TRIGGER portal_benutzer_kein_loeschen BEFORE DELETE ON portale_portalbenutzer
  FOR EACH ROW EXECUTE FUNCTION portal_benutzer_kein_loeschen();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS portal_protokoll_unveraenderlich ON portale_portalprotokoll;
DROP TRIGGER IF EXISTS portal_lb_gobd ON portale_lieferantenbestaetigung;
DROP TRIGGER IF EXISTS portal_benutzer_kein_loeschen ON portale_portalbenutzer;
DROP FUNCTION IF EXISTS portal_protokoll_unveraenderlich();
DROP FUNCTION IF EXISTS portal_lb_gobd();
DROP FUNCTION IF EXISTS portal_benutzer_kein_loeschen();
DROP FUNCTION IF EXISTS portal_nur_verweise_geleert(jsonb, jsonb, text[]);
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("portale", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
