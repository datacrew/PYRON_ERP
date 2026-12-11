"""GoBD-Schutz auf Datenbankebene (PostgreSQL), P5 C1.

* ``zoll_kalkulation_unveraenderlich`` / ``zoll_kalkpos_unveraenderlich``: Einfuhrkalkulationen sind reine
  Anfügetabellen (Referenzwerte werden mit eingefrorenen Sätzen gespeichert).
* ``zoll_zollsatz_historie``: Ein wirksamer Zollsatz (gueltig_ab ≤ heute, Zeitzone Europe/Berlin) ist in Warennummer,
  Land, Beginn und Sätzen unveränderbar und nicht löschbar; ``gueltig_bis`` darf nur nach vorne bzw. frühestens auf
  gestern gesetzt werden, ein abgelaufener Satz ist vollständig gesperrt (keine Rückwirkung).
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION zoll_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'GoBD: % ist unveränderbar (nur Anfügen erlaubt)', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION zoll_zollsatz_historie() RETURNS trigger AS $$
DECLARE
  heute date := (now() AT TIME ZONE 'Europe/Berlin')::date;
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.gueltig_ab <= heute THEN
      RAISE EXCEPTION 'GoBD: wirksamer Zollsatz % darf nicht gelöscht werden', OLD.id;
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.gueltig_ab <= heute THEN
    IF OLD.gueltig_bis IS NOT NULL AND OLD.gueltig_bis < heute THEN
      RAISE EXCEPTION 'GoBD: abgelaufener Zollsatz % ist unveränderbar', OLD.id;
    END IF;
    IF NEW.warennummer IS DISTINCT FROM OLD.warennummer OR NEW.ursprungsland IS DISTINCT FROM OLD.ursprungsland
       OR NEW.gueltig_ab IS DISTINCT FROM OLD.gueltig_ab
       OR NEW.drittlandszollsatz IS DISTINCT FROM OLD.drittlandszollsatz
       OR NEW.praeferenzzollsatz IS DISTINCT FROM OLD.praeferenzzollsatz
       OR NEW.eust_satz IS DISTINCT FROM OLD.eust_satz THEN
      RAISE EXCEPTION 'GoBD: wirksamer Zollsatz % – Sätze nicht rückwirkend änderbar (neuen Satz anlegen)', OLD.id;
    END IF;
    IF NEW.gueltig_bis IS DISTINCT FROM OLD.gueltig_bis
       AND (NEW.gueltig_bis IS NULL OR NEW.gueltig_bis < heute - 1) THEN
      RAISE EXCEPTION 'GoBD: Gültigkeit von Zollsatz % nicht rückwirkend änderbar', OLD.id;
    END IF;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS zoll_kalkulation_unveraenderlich ON zoll_einfuhrkalkulation;
CREATE TRIGGER zoll_kalkulation_unveraenderlich BEFORE UPDATE OR DELETE ON zoll_einfuhrkalkulation
  FOR EACH ROW EXECUTE FUNCTION zoll_unveraenderlich();
DROP TRIGGER IF EXISTS zoll_kalkpos_unveraenderlich ON zoll_einfuhrkalkulationsposition;
CREATE TRIGGER zoll_kalkpos_unveraenderlich BEFORE UPDATE OR DELETE ON zoll_einfuhrkalkulationsposition
  FOR EACH ROW EXECUTE FUNCTION zoll_unveraenderlich();
DROP TRIGGER IF EXISTS zoll_zollsatz_historie ON zoll_zollsatz;
CREATE TRIGGER zoll_zollsatz_historie BEFORE UPDATE OR DELETE ON zoll_zollsatz
  FOR EACH ROW EXECUTE FUNCTION zoll_zollsatz_historie();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS zoll_kalkulation_unveraenderlich ON zoll_einfuhrkalkulation;
DROP TRIGGER IF EXISTS zoll_kalkpos_unveraenderlich ON zoll_einfuhrkalkulationsposition;
DROP TRIGGER IF EXISTS zoll_zollsatz_historie ON zoll_zollsatz;
DROP FUNCTION IF EXISTS zoll_unveraenderlich();
DROP FUNCTION IF EXISTS zoll_zollsatz_historie();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("zoll", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
