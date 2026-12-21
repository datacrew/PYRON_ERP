"""GoBD-Schutz der Materialbereitstellung auf Datenbankebene (PostgreSQL), P6 A5.

* ``mb_liste_gobd``: Quittierte und stornierte Bereitstelllisten sind weder änderbar noch löschbar. Bei der
  Quittierung muss die SHA-256-Prüfsumme zum festgeschriebenen Inhalt passen. Die Nummer ist unveränderlich; eine
  Liste mit Buchungen ist nicht löschbar.
* ``mb_position_gobd``: Positionen quittierter bzw. stornierter Listen können weder ergänzt, geändert noch gelöscht
  werden; Material und Auftragsbezug einer Position sind unveränderlich.
* ``mb_buchung_unveraenderlich``: Das Bereitstelljournal ist nur fortschreibbar (keine Änderung, keine Löschung).
  Die zugehörigen Lagerbewegungen sind zusätzlich durch die Trigger des Lagerjournals geschützt.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION mb_liste_gobd() RETURNS trigger AS $$
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') AND OLD.status IN ('QUITTIERT', 'STORNIERT') THEN
    RAISE EXCEPTION 'GoBD: Bereitstellliste % ist % und unveränderlich', OLD.nummer, lower(OLD.status);
  END IF;
  IF TG_OP = 'DELETE' THEN
    IF EXISTS (SELECT 1 FROM materialbereitstellung_bereitstellbuchung b
               JOIN materialbereitstellung_bereitstellposition p ON p.id = b.position_id
               WHERE p.liste_id = OLD.id) THEN
      RAISE EXCEPTION 'GoBD: Bereitstellliste % hat Buchungen und kann nicht gelöscht werden', OLD.nummer;
    END IF;
    RETURN OLD;
  END IF;
  IF TG_OP = 'UPDATE' AND NEW.nummer IS DISTINCT FROM OLD.nummer THEN
    RAISE EXCEPTION 'GoBD: Nummer der Bereitstellliste % ist unveränderlich', OLD.nummer;
  END IF;
  IF NEW.status = 'QUITTIERT' AND (NEW.inhalt = ''
       OR NEW.pruefsumme <> encode(sha256(convert_to(NEW.inhalt, 'UTF8')), 'hex')) THEN
    RAISE EXCEPTION 'GoBD: Bereitstellliste % – Inhalt oder Prüfsumme der Quittierung fehlt bzw. passt nicht', NEW.nummer;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION mb_position_gobd() RETURNS trigger AS $$
DECLARE
  st text;
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') THEN
    SELECT status INTO st FROM materialbereitstellung_bereitstellliste WHERE id = OLD.liste_id;
    IF st IN ('QUITTIERT', 'STORNIERT') THEN
      RAISE EXCEPTION 'GoBD: Positionen einer quittierten bzw. stornierten Bereitstellliste sind unveränderlich';
    END IF;
  END IF;
  IF TG_OP = 'UPDATE' AND (NEW.artikel_id <> OLD.artikel_id OR NEW.fa_material_id <> OLD.fa_material_id
                           OR NEW.liste_id <> OLD.liste_id) THEN
    RAISE EXCEPTION 'GoBD: Material und Auftragsbezug einer Bereitstellposition sind unveränderlich';
  END IF;
  IF TG_OP = 'INSERT' THEN
    SELECT status INTO st FROM materialbereitstellung_bereitstellliste WHERE id = NEW.liste_id;
    IF st IN ('QUITTIERT', 'STORNIERT') THEN
      RAISE EXCEPTION 'GoBD: quittierte bzw. stornierte Bereitstellliste kann nicht ergänzt werden';
    END IF;
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION mb_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'Materialbereitstellung: Journal (%) ist unveränderlich – bitte eine Rücklagerung buchen', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS mb_liste_gobd ON materialbereitstellung_bereitstellliste;
CREATE TRIGGER mb_liste_gobd BEFORE INSERT OR UPDATE OR DELETE ON materialbereitstellung_bereitstellliste
  FOR EACH ROW EXECUTE FUNCTION mb_liste_gobd();
DROP TRIGGER IF EXISTS mb_position_gobd ON materialbereitstellung_bereitstellposition;
CREATE TRIGGER mb_position_gobd BEFORE INSERT OR UPDATE OR DELETE ON materialbereitstellung_bereitstellposition
  FOR EACH ROW EXECUTE FUNCTION mb_position_gobd();
DROP TRIGGER IF EXISTS mb_buchung_unveraenderlich ON materialbereitstellung_bereitstellbuchung;
CREATE TRIGGER mb_buchung_unveraenderlich BEFORE UPDATE OR DELETE ON materialbereitstellung_bereitstellbuchung
  FOR EACH ROW EXECUTE FUNCTION mb_unveraenderlich();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS mb_liste_gobd ON materialbereitstellung_bereitstellliste;
DROP TRIGGER IF EXISTS mb_position_gobd ON materialbereitstellung_bereitstellposition;
DROP TRIGGER IF EXISTS mb_buchung_unveraenderlich ON materialbereitstellung_bereitstellbuchung;
DROP FUNCTION IF EXISTS mb_liste_gobd();
DROP FUNCTION IF EXISTS mb_position_gobd();
DROP FUNCTION IF EXISTS mb_unveraenderlich();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("materialbereitstellung", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
