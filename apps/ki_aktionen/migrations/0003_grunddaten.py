"""Grunddaten KI-Entwürfe & Aktionen (idempotent): Nummernkreis „KIVORSCHLAG" (KV-, jahresbezogen)."""
from django.db import migrations


def anlegen(apps, schema_editor):
    Nummernkreis = apps.get_model("core", "Nummernkreis")
    Nummernkreis.objects.get_or_create(code="KIVORSCHLAG", defaults={
        "bezeichnung": "KI-Vorschläge", "praefix": "KV-", "jahresbezogen": True, "stellen": 5})


class Migration(migrations.Migration):
    dependencies = [("ki_aktionen", "0002_trigger"), ("core", "0001_initial")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
