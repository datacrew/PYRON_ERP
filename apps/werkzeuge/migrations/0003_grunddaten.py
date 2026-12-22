"""Grunddaten Werkzeugverwaltung (idempotent): Nummernkreis „WERKZEUG" (WZ-, fortlaufend, nicht jahresbezogen).

Werkzeuge haben eine lange Lebensdauer – die Nummer bleibt über Jahre gleich und wird deshalb nicht je Jahr neu
begonnen. Eine bereits vorhandene Werkzeugnummer (z. B. eingeschlagene Nummer) kann beim Anlegen manuell
übernommen werden.
"""
from django.db import migrations


def anlegen(apps, schema_editor):
    Nummernkreis = apps.get_model("core", "Nummernkreis")
    Nummernkreis.objects.get_or_create(code="WERKZEUG", defaults={
        "bezeichnung": "Werkzeuge und Vorrichtungen (Werkzeugverwaltung)", "praefix": "WZ-", "jahresbezogen": False,
        "stellen": 5})


class Migration(migrations.Migration):
    dependencies = [("werkzeuge", "0002_trigger"), ("core", "0001_initial")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
