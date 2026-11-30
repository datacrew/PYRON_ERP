"""Versandprotokoll unveränderbar machen (PostgreSQL-Trigger) und Standard-E-Mail-Vorlagen anlegen.

postfach_versand: Löschen verboten. Ein Eintrag im Status WARTET darf genau einmal abgeschlossen werden
(Status, Fehlertext, „vorübergehend“, Sendezeitpunkt); alle übrigen Felder sind ab dem Anlegen eingefroren.
Einzige weitere Änderung: benutzer_id → NULL, wenn ein Benutzerkonto gelöscht wird (der Name bleibt erhalten).
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION postfach_versand_schutz() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'Versandprotokoll: Eintrag % darf nicht gelöscht werden', OLD.message_id;
  END IF;
  IF ROW(NEW.erstellt_am, NEW.benutzer_name, NEW.postfach_id, NEW.absender, NEW.objekt_typ_id, NEW.objekt_id,
         NEW.belegart, NEW.belegnummer, NEW.partner_id, NEW.an, NEW.cc, NEW.bcc, NEW.betreff, NEW.text,
         NEW.anhaenge, NEW.message_id, NEW.sammelversand, NEW.wiederholung_von_id, NEW.versuch)
     IS DISTINCT FROM
     ROW(OLD.erstellt_am, OLD.benutzer_name, OLD.postfach_id, OLD.absender, OLD.objekt_typ_id, OLD.objekt_id,
         OLD.belegart, OLD.belegnummer, OLD.partner_id, OLD.an, OLD.cc, OLD.bcc, OLD.betreff, OLD.text,
         OLD.anhaenge, OLD.message_id, OLD.sammelversand, OLD.wiederholung_von_id, OLD.versuch) THEN
    RAISE EXCEPTION 'Versandprotokoll: Inhalt von Eintrag % ist unveränderbar', OLD.message_id;
  END IF;
  IF NEW.benutzer_id IS DISTINCT FROM OLD.benutzer_id AND NEW.benutzer_id IS NOT NULL THEN
    RAISE EXCEPTION 'Versandprotokoll: Benutzer von Eintrag % ist unveränderbar', OLD.message_id;
  END IF;
  IF ROW(NEW.status, NEW.fehler, NEW.voruebergehend, NEW.gesendet_am)
     IS DISTINCT FROM ROW(OLD.status, OLD.fehler, OLD.voruebergehend, OLD.gesendet_am) THEN
    IF OLD.status <> 'WARTET' THEN
      RAISE EXCEPTION 'Versandprotokoll: Eintrag % ist abgeschlossen (%)', OLD.message_id, OLD.status;
    END IF;
    IF NEW.status NOT IN ('GESENDET', 'FEHLER') THEN
      RAISE EXCEPTION 'Versandprotokoll: unzulässiger Statusübergang % → %', OLD.status, NEW.status;
    END IF;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS postfach_versand_unveraenderlich ON postfach_versand;
CREATE TRIGGER postfach_versand_unveraenderlich BEFORE UPDATE OR DELETE ON postfach_versand
  FOR EACH ROW EXECUTE FUNCTION postfach_versand_schutz();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS postfach_versand_unveraenderlich ON postfach_versand;
DROP FUNCTION IF EXISTS postfach_versand_schutz();
"""

GRUSS = "\n\nMit freundlichen Grüßen\n{{ benutzer }}\n{{ mandant }}"

VORLAGEN = [
    ("ANGEBOT", "Angebot {{ nummer }} – {{ mandant }}",
     "{{ anrede }},\n\nvielen Dank für Ihre Anfrage. Anbei erhalten Sie unser Angebot {{ nummer }} vom {{ datum }} "
     "über {{ betrag }}.\n\nFür Rückfragen stehen wir Ihnen gerne zur Verfügung."),
    ("AUFTRAG", "Auftragsbestätigung {{ nummer }}{% if referenz %} zu Ihrer Bestellung {{ referenz }}{% endif %}",
     "{{ anrede }},\n\nvielen Dank für Ihren Auftrag. Anbei erhalten Sie unsere Auftragsbestätigung {{ nummer }} "
     "vom {{ datum }}. Bitte prüfen Sie die Angaben."),
    ("LIEFERSCHEIN", "Lieferschein {{ nummer }}",
     "{{ anrede }},\n\nanbei erhalten Sie den Lieferschein {{ nummer }} vom {{ datum }}."),
    ("RECHNUNG", "Rechnung {{ nummer }} – {{ mandant }}",
     "{{ anrede }},\n\nanbei erhalten Sie unsere Rechnung {{ nummer }} vom {{ datum }} über {{ betrag }}"
     "{% if faellig_am %}, zahlbar bis {{ faellig_am }}{% endif %}.\n\nDie Rechnung liegt als ZUGFeRD-PDF "
     "(EN 16931) bei – die eingebettete XML-Datei kann direkt in Ihre Buchhaltung übernommen werden."),
    ("GUTSCHRIFT", "Gutschrift {{ nummer }} – {{ mandant }}",
     "{{ anrede }},\n\nanbei erhalten Sie unsere Gutschrift {{ nummer }} vom {{ datum }} über {{ betrag }} "
     "als ZUGFeRD-PDF."),
    ("ANFRAGE", "Anfrage {{ nummer }} – {{ mandant }}",
     "{{ anrede }},\n\nbitte senden Sie uns ein Angebot zu unserer beiliegenden Anfrage {{ nummer }} vom {{ datum }}."),
    ("BESTELLUNG", "Bestellung {{ nummer }} – {{ mandant }}",
     "{{ anrede }},\n\nanbei erhalten Sie unsere Bestellung {{ nummer }} vom {{ datum }}. Bitte bestätigen Sie den "
     "Auftrag und den Liefertermin und geben Sie unsere Bestellnummer auf Lieferschein und Rechnung an."),
    ("MAHNUNG", "{{ mahnstufe }} – Kundennummer {{ partner_nummer }}",
     "{{ anrede }},\n\nsicher haben Sie es übersehen: Laut unserer Buchhaltung sind noch Posten über insgesamt "
     "{{ betrag }} offen. Details entnehmen Sie bitte der beigefügten {{ mahnstufe }}.\n\nBitte überweisen Sie den "
     "Betrag bis zum {{ faellig_am }}. Sollte sich Ihre Zahlung mit diesem Schreiben überschnitten haben, betrachten "
     "Sie es bitte als gegenstandslos."),
    (None, "{{ belegart }} {{ nummer }} – {{ mandant }}",
     "{{ anrede }},\n\nanbei erhalten Sie {{ belegart }} {{ nummer }} vom {{ datum }}."),
]


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


def vorlagen_anlegen(apps, schema_editor):
    EmailVorlage = apps.get_model("postfach", "EmailVorlage")
    for belegart, betreff, text in VORLAGEN:
        EmailVorlage.objects.get_or_create(belegart=belegart, defaults={"betreff": betreff, "text": text + GRUSS})


class Migration(migrations.Migration):
    dependencies = [("postfach", "0002_versand")]

    operations = [
        migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS)),
        migrations.RunPython(vorlagen_anlegen, migrations.RunPython.noop),
    ]
