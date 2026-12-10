"""Audit-Schutz auf Datenbankebene (PostgreSQL), zusätzlich zum Schutz im Modell:

* gebuchte IC-Verrechnungen: unveränderbar; einzig erlaubt ist der Statuswechsel GEBUCHT → STORNIERT samt
  Storno-Feldern (Buchungsinhalt bleibt gleich); Löschen nur im Entwurf,
* abgeschlossene Saldenabstimmungen: weder Änderung noch Löschung (Siegel),
* IC-Protokoll: reine Anfügetabelle.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION intercompany_verrechnung_schutz() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.status <> 'ENTWURF' THEN
      RAISE EXCEPTION 'GoBD: gebuchte IC-Verrechnung % darf nicht gelöscht werden', OLD.nummer;
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.status = 'ENTWURF' THEN
    RETURN NEW;
  END IF;
  IF OLD.status = 'GEBUCHT' AND NEW.status = 'STORNIERT'
     AND NEW.nummer IS NOT DISTINCT FROM OLD.nummer
     AND NEW.gesellschaft_id = OLD.gesellschaft_id AND NEW.richtung = OLD.richtung AND NEW.art = OLD.art
     AND NEW.datum = OLD.datum AND NEW.text = OLD.text AND NEW.gegenkonto_id = OLD.gegenkonto_id
     AND NEW.steuerschluessel = OLD.steuerschluessel AND NEW.betrag_netto = OLD.betrag_netto
     AND NEW.betrag_steuer = OLD.betrag_steuer AND NEW.betrag_brutto = OLD.betrag_brutto
     AND NEW.buchung_id IS NOT DISTINCT FROM OLD.buchung_id AND NEW.herkunft = OLD.herkunft
     AND NEW.fremdreferenz = OLD.fremdreferenz AND NEW.storno_buchung_id IS NOT NULL THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'GoBD: IC-Verrechnung % ist % und unveränderbar', OLD.nummer, OLD.status;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION intercompany_abstimmung_schutz() RETURNS trigger AS $$
BEGIN
  IF OLD.status = 'ABGESCHLOSSEN' THEN
    RAISE EXCEPTION 'GoBD: IC-Saldenabstimmung % ist abgeschlossen und versiegelt', OLD.nummer;
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION intercompany_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'GoBD: % ist unveränderbar (nur Anfügen erlaubt)', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS intercompany_verrechnung_gobd ON intercompany_icverrechnung;
CREATE TRIGGER intercompany_verrechnung_gobd BEFORE UPDATE OR DELETE ON intercompany_icverrechnung
  FOR EACH ROW EXECUTE FUNCTION intercompany_verrechnung_schutz();
DROP TRIGGER IF EXISTS intercompany_abstimmung_gobd ON intercompany_icabstimmung;
CREATE TRIGGER intercompany_abstimmung_gobd BEFORE UPDATE OR DELETE ON intercompany_icabstimmung
  FOR EACH ROW EXECUTE FUNCTION intercompany_abstimmung_schutz();
DROP TRIGGER IF EXISTS intercompany_protokoll_unveraenderlich ON intercompany_icprotokoll;
CREATE TRIGGER intercompany_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON intercompany_icprotokoll
  FOR EACH ROW EXECUTE FUNCTION intercompany_unveraenderlich();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS intercompany_verrechnung_gobd ON intercompany_icverrechnung;
DROP TRIGGER IF EXISTS intercompany_abstimmung_gobd ON intercompany_icabstimmung;
DROP TRIGGER IF EXISTS intercompany_protokoll_unveraenderlich ON intercompany_icprotokoll;
DROP FUNCTION IF EXISTS intercompany_verrechnung_schutz();
DROP FUNCTION IF EXISTS intercompany_abstimmung_schutz();
DROP FUNCTION IF EXISTS intercompany_unveraenderlich();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("intercompany", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
