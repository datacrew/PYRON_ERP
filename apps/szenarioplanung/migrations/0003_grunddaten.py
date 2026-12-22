"""Grunddaten Szenarioplanung (idempotent): Nummernkreis „SZENARIO" (SZ-, jahresbezogen)."""
from django.db import migrations


def anlegen(apps, schema_editor):
    Nummernkreis = apps.get_model("core", "Nummernkreis")
    Nummernkreis.objects.get_or_create(code="SZENARIO", defaults={
        "bezeichnung": "Szenarien (Szenarioplanung)", "praefix": "SZ-", "jahresbezogen": True, "stellen": 4})


class Migration(migrations.Migration):
    dependencies = [("szenarioplanung", "0002_trigger"), ("core", "0001_initial")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
