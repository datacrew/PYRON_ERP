"""Datenmigration: Standardformate (100 × 50, 62 × 29, A4-Bogen 3 × 7) und Standardvorlagen je Datenkontext."""
from django.db import migrations


def anlegen(apps, schema_editor):
    from apps.etiketten.standard import standard_anlegen

    standard_anlegen(apps)


class Migration(migrations.Migration):
    dependencies = [("etiketten", "0002_gobd_trigger")]
    # Rückwärts nichts tun: Standardversionen sind per Trigger unveränderlich.
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
