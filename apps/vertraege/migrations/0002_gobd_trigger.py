"""GoBD-Schutz auf Datenbankebene (PostgreSQL), P5 E9 Verträge.

* ``vt_vertrag_gobd``: Verträge sind nicht löschbar (stornieren statt löschen). Beendete und stornierte Verträge
  sind unveränderbar; ein freigegebener Vertrag kann nicht in den Entwurf zurück, die Versionsnummer nicht sinken
  und der Freigabe-Nachweis nach dem Setzen nicht mehr geändert werden. Der Übergang Entwurf → Aktiv verlangt
  Freigabezeitpunkt und passende SHA-256-Prüfsumme des Freigabe-Nachweises.
* ``vt_version_gobd``: Versionen werden lückenlos fortlaufend angelegt; die Prüfsumme muss
  SHA-256(Vorgänger-Prüfsumme + Inhalt) sein und auf die letzte Version desselben Vertrags verweisen
  (Hashkette). Danach sind Versionen unveränderbar und nicht löschbar.
* ``vt_protokoll_unveraenderlich``: Einträge des Vertragsprotokolls sind unveränderbar und nicht löschbar.

Erlaubt bleibt nur das automatische Leeren von Benutzer-Verweisen (ON DELETE SET NULL).
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION vt_nur_verweise_geleert(alt jsonb, neu jsonb, spalten text[]) RETURNS boolean AS $$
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

CREATE OR REPLACE FUNCTION vt_vertrag_gobd() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'GoBD: Vertrag % kann nicht gelöscht werden – stornieren', OLD.nummer;
  END IF;
  IF OLD.status IN ('BEENDET', 'STORNIERT') THEN
    IF vt_nur_verweise_geleert(to_jsonb(OLD), to_jsonb(NEW),
                               ARRAY['verantwortlich_id', 'freigegeben_von_id', 'erstellt_von_id']) THEN
      RETURN NEW;
    END IF;
    RAISE EXCEPTION 'GoBD: Vertrag % ist % und unveränderbar', OLD.nummer, OLD.status;
  END IF;
  IF OLD.status <> 'ENTWURF' AND NEW.status IN ('ENTWURF', 'STORNIERT') THEN
    RAISE EXCEPTION 'GoBD: Vertrag % ist freigegeben – zurück in den Entwurf bzw. Storno nicht möglich', OLD.nummer;
  END IF;
  IF NEW.version < OLD.version THEN
    RAISE EXCEPTION 'GoBD: Vertrag % – Versionsnummer darf nicht sinken', OLD.nummer;
  END IF;
  IF OLD.nachweis_pruefsumme <> '' AND (NEW.nachweis IS DISTINCT FROM OLD.nachweis
       OR NEW.nachweis_pruefsumme IS DISTINCT FROM OLD.nachweis_pruefsumme
       OR NEW.freigegeben_am IS DISTINCT FROM OLD.freigegeben_am) THEN
    RAISE EXCEPTION 'GoBD: Vertrag % – Freigabe-Nachweis ist festgeschrieben', OLD.nummer;
  END IF;
  IF OLD.status = 'ENTWURF' AND NEW.status IN ('AKTIV', 'GEKUENDIGT', 'BEENDET') THEN
    IF NEW.freigegeben_am IS NULL OR NEW.nachweis = ''
       OR NEW.nachweis_pruefsumme <> encode(sha256(convert_to(NEW.nachweis, 'UTF8')), 'hex') THEN
      RAISE EXCEPTION 'GoBD: Vertrag % – Freigabe-Nachweis fehlt oder Prüfsumme passt nicht', NEW.nummer;
    END IF;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION vt_version_gobd() RETURNS trigger AS $$
DECLARE
  letzte_version integer;
  letzte_summe text;
BEGIN
  IF TG_OP = 'INSERT' THEN
    PERFORM 1 FROM vertraege_vertrag WHERE id = NEW.vertrag_id FOR UPDATE;
    SELECT version, pruefsumme INTO letzte_version, letzte_summe FROM vertraege_vertragversion
      WHERE vertrag_id = NEW.vertrag_id ORDER BY version DESC LIMIT 1;
    IF NEW.version <> COALESCE(letzte_version, 0) + 1 THEN
      RAISE EXCEPTION 'GoBD: Vertragsversion % passt nicht zur Versionsfolge (erwartet %)',
        NEW.version, COALESCE(letzte_version, 0) + 1;
    END IF;
    IF NEW.vorgaenger_pruefsumme <> COALESCE(letzte_summe, '') THEN
      RAISE EXCEPTION 'GoBD: Vertragsversion % – Hashkette unterbrochen (Vorgänger-Prüfsumme)', NEW.version;
    END IF;
    IF NEW.pruefsumme <> encode(sha256(convert_to(NEW.vorgaenger_pruefsumme || NEW.inhalt, 'UTF8')), 'hex') THEN
      RAISE EXCEPTION 'GoBD: Vertragsversion % – Prüfsumme passt nicht zum Inhalt', NEW.version;
    END IF;
    RETURN NEW;
  END IF;
  IF TG_OP = 'UPDATE' AND vt_nur_verweise_geleert(to_jsonb(OLD), to_jsonb(NEW), ARRAY['benutzer_id']) THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'GoBD: Vertragsversionen sind unveränderbar';
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION vt_unveraenderlich() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND vt_nur_verweise_geleert(to_jsonb(OLD), to_jsonb(NEW), ARRAY['benutzer_id']) THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'GoBD: % ist unveränderbar', TG_ARGV[0];
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS vt_vertrag_gobd ON vertraege_vertrag;
CREATE TRIGGER vt_vertrag_gobd BEFORE UPDATE OR DELETE ON vertraege_vertrag
  FOR EACH ROW EXECUTE FUNCTION vt_vertrag_gobd();
DROP TRIGGER IF EXISTS vt_version_gobd ON vertraege_vertragversion;
CREATE TRIGGER vt_version_gobd BEFORE INSERT OR UPDATE OR DELETE ON vertraege_vertragversion
  FOR EACH ROW EXECUTE FUNCTION vt_version_gobd();
DROP TRIGGER IF EXISTS vt_protokoll_unveraenderlich ON vertraege_vertragprotokoll;
CREATE TRIGGER vt_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON vertraege_vertragprotokoll
  FOR EACH ROW EXECUTE FUNCTION vt_unveraenderlich('Vertragsprotokoll');
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS vt_vertrag_gobd ON vertraege_vertrag;
DROP TRIGGER IF EXISTS vt_version_gobd ON vertraege_vertragversion;
DROP TRIGGER IF EXISTS vt_protokoll_unveraenderlich ON vertraege_vertragprotokoll;
DROP FUNCTION IF EXISTS vt_vertrag_gobd();
DROP FUNCTION IF EXISTS vt_version_gobd();
DROP FUNCTION IF EXISTS vt_unveraenderlich();
DROP FUNCTION IF EXISTS vt_nur_verweise_geleert(jsonb, jsonb, text[]);
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("vertraege", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
