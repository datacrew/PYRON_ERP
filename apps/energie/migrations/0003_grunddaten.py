"""Grunddaten Energie & Medien (idempotent): Nummernkreis „ENERGIE" (EN-, jahresbezogen) und Standardmedien.

Standardmedien (ohne Verrechnungspreis, jederzeit anpassbar bzw. deaktivierbar): Strom (kWh), Erdgas (m³),
Wasser (m³), Druckluft (Nm³), Wärme (kWh). Bestehende Medien mit gleichem Code bleiben unverändert.
"""
from django.db import migrations

MEDIEN = [
    ("STROM", "Strom", "kWh", 10),
    ("ERDGAS", "Erdgas", "m³", 20),
    ("WASSER", "Wasser", "m³", 30),
    ("DRUCKLUFT", "Druckluft", "Nm³", 40),
    ("WAERME", "Wärme / Fernwärme", "kWh", 50),
]


def anlegen(apps, schema_editor):
    Nummernkreis = apps.get_model("core", "Nummernkreis")
    Nummernkreis.objects.get_or_create(code="ENERGIE", defaults={
        "bezeichnung": "Energie- und Medienerfassungen", "praefix": "EN-", "jahresbezogen": True, "stellen": 5})
    Medium = apps.get_model("energie", "Medium")
    for code, bezeichnung, einheit, reihenfolge in MEDIEN:
        Medium.objects.get_or_create(code=code, defaults={"bezeichnung": bezeichnung, "einheit": einheit,
                                                          "reihenfolge": reihenfolge})


class Migration(migrations.Migration):
    dependencies = [("energie", "0002_trigger"), ("core", "0001_initial")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
