"""Grunddaten Schichtübergabebuch (idempotent, bestehende Einträge bleiben unverändert):

* Nummernkreise „SCHICHTBUCH" (SB-) für Einträge und „SCHICHTUEBERGABE" (SU-) für Übergaben, jahresbezogen.
* Standard-Dreischichtmodell Früh 06–14, Spät 14–22, Nacht 22–06 Uhr (anpassbar unter Schichtbuch → Schichten).
"""
from datetime import time

from django.db import migrations


def anlegen(apps, schema_editor):
    Nummernkreis = apps.get_model("core", "Nummernkreis")
    Nummernkreis.objects.get_or_create(code="SCHICHTBUCH", defaults={
        "bezeichnung": "Schichtbuch-Einträge", "praefix": "SB-", "jahresbezogen": True, "stellen": 5})
    Nummernkreis.objects.get_or_create(code="SCHICHTUEBERGABE", defaults={
        "bezeichnung": "Schichtübergaben", "praefix": "SU-", "jahresbezogen": True, "stellen": 5})
    Schicht = apps.get_model("schichtbuch", "Schicht")
    if not Schicht.objects.exists():
        for i, (code, name, von, bis) in enumerate((("F", "Frühschicht", 6, 14), ("S", "Spätschicht", 14, 22),
                                                    ("N", "Nachtschicht", 22, 6)), start=1):
            Schicht.objects.create(code=code, bezeichnung=name, beginn=time(von), ende=time(bis), reihenfolge=i)


class Migration(migrations.Migration):
    dependencies = [("schichtbuch", "0002_gobd_trigger"), ("core", "0001_initial")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
