"""Schutz der Energieerfassung auf Datenbankebene (PostgreSQL), P6 D6.

* ``en_protokoll_unveraenderlich``: Das Energieprotokoll ist nur fortschreibbar.
* ``en_erfassung_schutz``: Erfassungen sind nicht löschbar und inhaltlich unveränderlich. Einzige erlaubte Änderung
  ist das einmalige Stornieren (Status GUELTIG → STORNIERT mit Grund); alle erfassten Werte (Menge, Einheit, Zeitraum,
  Bezug, Datenquelle, Zuordnung, Schätzkennzeichen, Zählerstände, Quelle) bleiben dabei unverändert.
* ``en_medium_schutz``: Code und Einheit eines Mediums sind unveränderlich, sobald Erfassungen dazu existieren.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION en_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'Energie: % ist unveränderlich', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION en_erfassung_schutz() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'Energie: Verbrauchserfassungen können nicht gelöscht werden (stornieren statt löschen)';
  END IF;
  IF OLD.status = 'STORNIERT' AND (NEW.status <> OLD.status OR NEW.storno_grund <> OLD.storno_grund
                                   OR NEW.storniert_am IS DISTINCT FROM OLD.storniert_am) THEN
    -- nur Benutzerverweise (ON DELETE SET NULL) dürfen sich noch ändern
    RAISE EXCEPTION 'Energie: stornierte Erfassungen sind unveränderlich';
  END IF;
  IF ROW(NEW.nummer, NEW.medium_id, NEW.menge, NEW.einheit, NEW.von, NEW.bis, NEW.auftrag_id, NEW.arbeitsplatz_id,
         NEW.anlage_id, NEW.messstelle_id, NEW.datenquelle, NEW.zuordnung, NEW.geschaetzt, NEW.schaetzgrundlage,
         NEW.stand_alt, NEW.stand_neu, NEW.berechnung::text, NEW.quelle_id, NEW.basiswert, NEW.bemerkung,
         NEW.erfasst_am)
     IS DISTINCT FROM
     ROW(OLD.nummer, OLD.medium_id, OLD.menge, OLD.einheit, OLD.von, OLD.bis, OLD.auftrag_id, OLD.arbeitsplatz_id,
         OLD.anlage_id, OLD.messstelle_id, OLD.datenquelle, OLD.zuordnung, OLD.geschaetzt, OLD.schaetzgrundlage,
         OLD.stand_alt, OLD.stand_neu, OLD.berechnung::text, OLD.quelle_id, OLD.basiswert, OLD.bemerkung,
         OLD.erfasst_am) THEN
    RAISE EXCEPTION 'Energie: erfasste Verbrauchswerte sind unveränderlich (Korrektur = Storno + Neuerfassung)';
  END IF;
  IF NEW.status = 'GUELTIG' THEN
    -- nur Benutzerverweise (ON DELETE SET NULL) dürfen sich ändern
    IF NEW.storno_grund <> OLD.storno_grund OR NEW.storniert_am IS DISTINCT FROM OLD.storniert_am THEN
      RAISE EXCEPTION 'Energie: Stornoangaben nur zusammen mit dem Storno';
    END IF;
    RETURN NEW;
  END IF;
  IF btrim(NEW.storno_grund) = '' OR NEW.storniert_am IS NULL THEN
    RAISE EXCEPTION 'Energie: ein Storno braucht Grund und Zeitpunkt';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION en_medium_schutz() RETURNS trigger AS $$
BEGIN
  IF (NEW.code <> OLD.code OR NEW.einheit <> OLD.einheit)
     AND EXISTS (SELECT 1 FROM energie_erfassung WHERE medium_id = OLD.id) THEN
    RAISE EXCEPTION 'Energie: Code und Einheit eines Mediums sind nach der ersten Erfassung unveränderlich';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS en_protokoll_unveraenderlich ON energie_protokoll;
CREATE TRIGGER en_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON energie_protokoll
  FOR EACH ROW EXECUTE FUNCTION en_unveraenderlich();
DROP TRIGGER IF EXISTS en_erfassung_schutz ON energie_erfassung;
CREATE TRIGGER en_erfassung_schutz BEFORE UPDATE OR DELETE ON energie_erfassung
  FOR EACH ROW EXECUTE FUNCTION en_erfassung_schutz();
DROP TRIGGER IF EXISTS en_medium_schutz ON energie_medium;
CREATE TRIGGER en_medium_schutz BEFORE UPDATE ON energie_medium
  FOR EACH ROW EXECUTE FUNCTION en_medium_schutz();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS en_protokoll_unveraenderlich ON energie_protokoll;
DROP TRIGGER IF EXISTS en_erfassung_schutz ON energie_erfassung;
DROP TRIGGER IF EXISTS en_medium_schutz ON energie_medium;
DROP FUNCTION IF EXISTS en_unveraenderlich();
DROP FUNCTION IF EXISTS en_erfassung_schutz();
DROP FUNCTION IF EXISTS en_medium_schutz();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("energie", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
