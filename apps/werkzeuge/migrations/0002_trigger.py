"""Schutz der Werkzeugverwaltung auf Datenbankebene (PostgreSQL), P6 D2.

* ``wz_werkzeug_schutz``: Werkzeuge sind nie löschbar, die Werkzeugnummer ist unveränderlich. Ein ausgemustertes
  Werkzeug ist endgültig (Status, Einsatzort und Zustand bleiben fest).
* ``wz_reservierung_schutz``: Reservierungen sind nie löschbar; Werkzeug und Erstellung sind fest. Erledigte und
  stornierte Reservierungen sind unveränderlich. Aktive Reservierungen (reserviert/ausgegeben) desselben Werkzeugs
  dürfen sich zeitlich nicht überschneiden – Sicherungsnetz zusätzlich zur Prüfung in ``services`` (dort mit
  Zeilensperre auf dem Werkzeug).
* ``wz_protokoll_unveraenderlich``: Das Werkzeugprotokoll ist nur fortschreibbar.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION wz_werkzeug_schutz() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'Werkzeugverwaltung: Werkzeuge werden nicht gelöscht – bitte ausmustern';
  END IF;
  IF NEW.nummer <> OLD.nummer THEN
    RAISE EXCEPTION 'Werkzeugverwaltung: die Werkzeugnummer % ist unveränderlich', OLD.nummer;
  END IF;
  IF OLD.status = 'AUSGEMUSTERT' AND (NEW.status <> OLD.status OR NEW.ort <> OLD.ort
       OR NEW.ort_arbeitsplatz_id IS DISTINCT FROM OLD.ort_arbeitsplatz_id OR NEW.zustand <> OLD.zustand
       OR NEW.ort_reservierung_id IS DISTINCT FROM OLD.ort_reservierung_id) THEN
    RAISE EXCEPTION 'Werkzeugverwaltung: Werkzeug % ist ausgemustert und unveränderlich', OLD.nummer;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION wz_reservierung_schutz() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'Werkzeugverwaltung: Reservierungen werden nicht gelöscht – bitte stornieren';
  END IF;
  IF TG_OP = 'UPDATE' THEN
    IF NEW.werkzeug_id <> OLD.werkzeug_id OR NEW.erstellt_am <> OLD.erstellt_am
       OR NEW.erstellt_von_id IS DISTINCT FROM OLD.erstellt_von_id THEN
      RAISE EXCEPTION 'Werkzeugverwaltung: Werkzeug und Erstellung einer Reservierung sind unveränderlich';
    END IF;
    IF OLD.status IN ('ERLEDIGT', 'STORNIERT') THEN
      RAISE EXCEPTION 'Werkzeugverwaltung: Reservierung (%) ist abgeschlossen und unveränderlich', OLD.status;
    END IF;
  END IF;
  IF NEW.status IN ('RESERVIERT', 'AUSGEGEBEN') AND EXISTS (
       SELECT 1 FROM werkzeuge_reservierung r
        WHERE r.werkzeug_id = NEW.werkzeug_id AND r.id <> NEW.id AND r.status IN ('RESERVIERT', 'AUSGEGEBEN')
          AND r.von <= NEW.bis AND NEW.von <= r.bis) THEN
    RAISE EXCEPTION 'Werkzeugverwaltung: das Werkzeug ist im Zeitraum % bis % bereits reserviert', NEW.von, NEW.bis;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION wz_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'Werkzeugverwaltung: Protokoll (%) ist unveränderlich', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS wz_werkzeug_schutz ON werkzeuge_werkzeug;
CREATE TRIGGER wz_werkzeug_schutz BEFORE UPDATE OR DELETE ON werkzeuge_werkzeug
  FOR EACH ROW EXECUTE FUNCTION wz_werkzeug_schutz();
DROP TRIGGER IF EXISTS wz_reservierung_schutz ON werkzeuge_reservierung;
CREATE TRIGGER wz_reservierung_schutz BEFORE INSERT OR UPDATE OR DELETE ON werkzeuge_reservierung
  FOR EACH ROW EXECUTE FUNCTION wz_reservierung_schutz();
DROP TRIGGER IF EXISTS wz_protokoll_unveraenderlich ON werkzeuge_werkzeugprotokoll;
CREATE TRIGGER wz_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON werkzeuge_werkzeugprotokoll
  FOR EACH ROW EXECUTE FUNCTION wz_unveraenderlich();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS wz_werkzeug_schutz ON werkzeuge_werkzeug;
DROP TRIGGER IF EXISTS wz_reservierung_schutz ON werkzeuge_reservierung;
DROP TRIGGER IF EXISTS wz_protokoll_unveraenderlich ON werkzeuge_werkzeugprotokoll;
DROP FUNCTION IF EXISTS wz_werkzeug_schutz();
DROP FUNCTION IF EXISTS wz_reservierung_schutz();
DROP FUNCTION IF EXISTS wz_unveraenderlich();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("werkzeuge", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
