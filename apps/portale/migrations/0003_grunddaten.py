"""Grunddaten: Nummernkreis für Lieferantenbestätigungen aus dem Portal (LB-JJJJ-0001, jahresbezogen;
idempotent, bestehende Einträge bleiben)."""
from django.db import migrations


def anlegen(apps, schema_editor):
    Nummernkreis = apps.get_model("core", "Nummernkreis")
    Nummernkreis.objects.get_or_create(code="LIEFERANTENBESTAETIGUNG", defaults={
        "bezeichnung": "Lieferantenbestätigungen (Portal)", "praefix": "LB-", "jahresbezogen": True, "stellen": 4})


class Migration(migrations.Migration):
    dependencies = [("portale", "0002_gobd_trigger"), ("core", "0001_initial")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
