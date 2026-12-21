"""Grunddaten Materialbereitstellung (idempotent): Nummernkreis „BEREITSTELLUNG“ (BS-, jahresbezogen).

Lagerorte und Bereitstellorte werden bewusst **nicht** automatisch angelegt – sie hängen von der Hallenstruktur ab
(siehe deploy/INSTALLATION.md, Abschnitt Materialbereitstellung).
"""
from django.db import migrations


def anlegen(apps, schema_editor):
    Nummernkreis = apps.get_model("core", "Nummernkreis")
    Nummernkreis.objects.get_or_create(code="BEREITSTELLUNG", defaults={
        "bezeichnung": "Bereitstelllisten (Materialbereitstellung)", "praefix": "BS-", "jahresbezogen": True,
        "stellen": 5})


class Migration(migrations.Migration):
    dependencies = [("materialbereitstellung", "0002_gobd_trigger"), ("core", "0001_initial")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
