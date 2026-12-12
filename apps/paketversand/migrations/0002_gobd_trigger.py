"""Audit-Schutz auf Datenbankebene (PostgreSQL, GoBD):

* Versandprotokoll, Trackingereignisse und Packstücke sind reine Anfügetabellen.
* Sendungen sind nicht löschbar; Nummer, Lieferschein und Dienstleister sind fest, Sendungsnummer und
  Etikett-Prüfsumme nach dem ersten Setzen unveränderbar, eine stornierte Sendung bleibt storniert.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION paketversand_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'GoBD: % ist unveränderbar (nur Anfügen erlaubt)', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION paketversand_sendung_schutz() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'GoBD: Sendung % darf nicht gelöscht werden (Storno statt Löschen)', OLD.nummer;
  END IF;
  IF NEW.nummer IS DISTINCT FROM OLD.nummer OR NEW.lieferung_id IS DISTINCT FROM OLD.lieferung_id
     OR NEW.dienstleister_id IS DISTINCT FROM OLD.dienstleister_id OR NEW.erstellt_am IS DISTINCT FROM OLD.erstellt_am THEN
    RAISE EXCEPTION 'GoBD: Nummer, Lieferschein und Dienstleister der Sendung % sind unveränderbar', OLD.nummer;
  END IF;
  IF OLD.sendungsnummer <> '' AND NEW.sendungsnummer IS DISTINCT FROM OLD.sendungsnummer THEN
    RAISE EXCEPTION 'GoBD: Sendungsnummer der Sendung % ist unveränderbar', OLD.nummer;
  END IF;
  IF OLD.etikett_sha256 <> '' AND (NEW.etikett_sha256 IS DISTINCT FROM OLD.etikett_sha256
     OR NEW.etikett IS DISTINCT FROM OLD.etikett) THEN
    RAISE EXCEPTION 'GoBD: Versandetikett der Sendung % ist unveränderbar', OLD.nummer;
  END IF;
  IF OLD.status = 'STORNIERT' AND NEW.status <> 'STORNIERT' THEN
    RAISE EXCEPTION 'GoBD: Sendung % ist storniert', OLD.nummer;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS paketversand_protokoll_unveraenderlich ON paketversand_versandprotokoll;
CREATE TRIGGER paketversand_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON paketversand_versandprotokoll
  FOR EACH ROW EXECUTE FUNCTION paketversand_unveraenderlich();
DROP TRIGGER IF EXISTS paketversand_ereignis_unveraenderlich ON paketversand_trackingereignis;
CREATE TRIGGER paketversand_ereignis_unveraenderlich BEFORE UPDATE OR DELETE ON paketversand_trackingereignis
  FOR EACH ROW EXECUTE FUNCTION paketversand_unveraenderlich();
DROP TRIGGER IF EXISTS paketversand_packstueck_unveraenderlich ON paketversand_packstueck;
CREATE TRIGGER paketversand_packstueck_unveraenderlich BEFORE UPDATE OR DELETE ON paketversand_packstueck
  FOR EACH ROW EXECUTE FUNCTION paketversand_unveraenderlich();
DROP TRIGGER IF EXISTS paketversand_sendung_gobd ON paketversand_sendung;
CREATE TRIGGER paketversand_sendung_gobd BEFORE UPDATE OR DELETE ON paketversand_sendung
  FOR EACH ROW EXECUTE FUNCTION paketversand_sendung_schutz();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS paketversand_protokoll_unveraenderlich ON paketversand_versandprotokoll;
DROP TRIGGER IF EXISTS paketversand_ereignis_unveraenderlich ON paketversand_trackingereignis;
DROP TRIGGER IF EXISTS paketversand_packstueck_unveraenderlich ON paketversand_packstueck;
DROP TRIGGER IF EXISTS paketversand_sendung_gobd ON paketversand_sendung;
DROP FUNCTION IF EXISTS paketversand_unveraenderlich();
DROP FUNCTION IF EXISTS paketversand_sendung_schutz();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("paketversand", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
