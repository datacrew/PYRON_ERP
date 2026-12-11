"""Grunddaten: Nummernkreis „INTRA“ und Einstellungsdatensatz (idempotent, bestehende Einträge bleiben)."""
from django.db import migrations


def anlegen(apps, schema_editor):
    Nummernkreis = apps.get_model("core", "Nummernkreis")
    Nummernkreis.objects.get_or_create(code="INTRA", defaults={"bezeichnung": "Intrastat-Meldungen",
                                                               "praefix": "INTRA-", "jahresbezogen": True,
                                                               "stellen": 4})
    Einstellung = apps.get_model("intrastat", "IntrastatEinstellung")
    if not Einstellung.objects.exists():
        Einstellung.objects.create()


class Migration(migrations.Migration):
    dependencies = [("intrastat", "0002_gobd_trigger"), ("core", "0001_initial")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
