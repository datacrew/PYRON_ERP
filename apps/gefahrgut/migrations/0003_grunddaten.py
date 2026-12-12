"""Grunddaten: Nummernkreis „BEFOERDERUNGSPAPIER" (GG-) und einige UN-Nummern als Demo-Einträge.

Die UN-Einträge sind ein kleiner Auszug nach ADR 2025, Tabelle A (Kapitel 3.2) – OHNE GEWÄHR. Vor dem
Produktivbetrieb vom Gefahrgutbeauftragten prüfen lassen bzw. per CSV-Import aus einer lizenzierten Quelle
ersetzen. Idempotent: bestehende Einträge bleiben unverändert.

Der tägliche Zeitplan „Gefahrgut: Sicherheitsdatenblätter prüfen" kommt über ``apps.jobs.queue.STANDARD_ZEITPLAENE``
(``erp_grunddaten``)."""
from decimal import Decimal

from django.db import migrations

# un, benennung, klasse, klass.-code, gefahrzettel, vg, tunnel, kategorie, lq_grenze, lq_einheit, eq, umwelt
UN_DEMO = [
    ("1005", "AMMONIAK, WASSERFREI", "2", "2TC", "2.3+8", "", "C/D", 1, None, "L", "E0", True),
    ("1051", "CYANWASSERSTOFF, STABILISIERT", "6.1", "TF1", "6.1+3", "I", "D", 0, None, "L", "E0", True),
    ("1090", "ACETON", "3", "F1", "3", "II", "D/E", 2, "1", "L", "E2", False),
    ("1170", "ETHANOL (ETHYLALKOHOL)", "3", "F1", "3", "II", "D/E", 2, "1", "L", "E2", False),
    ("1203", "BENZIN", "3", "F1", "3", "II", "D/E", 2, "1", "L", "E2", True),
    ("1263", "FARBE", "3", "F1", "3", "III", "D/E", 3, "5", "L", "E1", False),
    ("1789", "CHLORWASSERSTOFFSÄURE", "8", "C1", "8", "II", "E", 2, "1", "L", "E2", False),
    ("1824", "NATRIUMHYDROXIDLÖSUNG", "8", "C5", "8", "II", "E", 2, "1", "L", "E2", False),
    ("1950", "DRUCKGASPACKUNGEN", "2", "5F", "2.1", "", "D", 2, "1", "L", "E0", False),
    ("1993", "ENTZÜNDBARER FLÜSSIGER STOFF, N.A.G.", "3", "F1", "3", "III", "D/E", 3, "5", "L", "E1", False),
    ("2794", "BATTERIEN, NASS, GEFÜLLT MIT SÄURE", "8", "C11", "8", "", "E", 3, "1", "L", "E0", False),
    ("3082", "UMWELTGEFÄHRDENDER STOFF, FLÜSSIG, N.A.G.", "9", "M6", "9", "III", "-", 3, "5", "L", "E1", True),
    ("3480", "LITHIUM-IONEN-BATTERIEN", "9", "M4", "9A", "", "E", 2, None, "KG", "E0", False),
]


def anlegen(apps, schema_editor):
    Nummernkreis = apps.get_model("core", "Nummernkreis")
    Nummernkreis.objects.get_or_create(code="BEFOERDERUNGSPAPIER",
                                       defaults={"bezeichnung": "Beförderungspapiere (Gefahrgut)", "praefix": "GG-",
                                                 "jahresbezogen": True, "stellen": 5})
    UNNummer = apps.get_model("gefahrgut", "UNNummer")
    for un, ben, kl, code, zettel, vg, tunnel, kat, lq, lq_e, eq, umwelt in UN_DEMO:
        UNNummer.objects.get_or_create(
            un_nummer=un, verpackungsgruppe=vg, variante="",
            defaults={"benennung": ben, "klasse": kl, "klassifizierungscode": code, "gefahrzettel": zettel,
                      "nebengefahren": "+".join(zettel.split("+")[1:]), "tunnelcode": tunnel,
                      "befoerderungskategorie": kat, "lq_grenze": Decimal(lq) if lq else None, "lq_einheit": lq_e,
                      "eq_code": eq, "umweltgefaehrdend": umwelt,
                      "bemerkung": "Demo-Eintrag (Auszug ADR 2025, ohne Gewähr) – vor Produktivbetrieb prüfen"})


class Migration(migrations.Migration):
    dependencies = [("gefahrgut", "0002_gobd_trigger"), ("core", "0001_initial")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
