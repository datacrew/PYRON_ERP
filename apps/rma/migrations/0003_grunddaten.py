"""Grunddaten: Katalog der Rückgabegründe und Nummernkreis „RMA" (idempotent, bestehende Einträge bleiben)."""
from django.db import migrations

GRUENDE = [
    ("DEFEKT", "Defekt / Funktionsstörung", True, 10),
    ("QUALITAET", "Qualitätsmangel / Spezifikation nicht erfüllt", True, 20),
    ("TRANSPORT", "Transportschaden", False, 30),
    ("FALSCH", "Falscher Artikel geliefert", False, 40),
    ("MENGE", "Überlieferung / Mengenabweichung", False, 50),
    ("NICHT_BENOETIGT", "Nicht mehr benötigt / Fehlbestellung", False, 60),
    ("SONSTIGE", "Sonstiger Grund", False, 90),
]


def anlegen(apps, schema_editor):
    Grund = apps.get_model("rma", "Rueckgabegrund")
    for code, bez, lief, rf in GRUENDE:
        Grund.objects.get_or_create(code=code, defaults={"bezeichnung": bez, "lieferantenbezug": lief,
                                                         "reihenfolge": rf})
    Nummernkreis = apps.get_model("core", "Nummernkreis")
    Nummernkreis.objects.get_or_create(code="RMA", defaults={"bezeichnung": "Retouren (RMA)", "praefix": "RMA-",
                                                             "jahresbezogen": True, "stellen": 5})


class Migration(migrations.Migration):
    dependencies = [("rma", "0002_gobd_trigger"), ("core", "0001_initial")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
