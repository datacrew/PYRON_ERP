"""Grunddaten Personal (idempotent, bestehende Daten bleiben unverändert):

* Nummernkreise „PERSONALVORGANG" (PV-) für freigegebene Vertragsstände und „PERSONALUNTERLAGE" (PU-) für
  Personalunterlagen, jahresbezogen.
* Arbeitszeitmodelle „VZ40" (Vollzeit 40 h, 5 Tage, 30 Urlaubstage) und „TZ20" (Teilzeit 20 h), anpassbar unter
  Personal → Arbeitszeitmodelle.
"""
from decimal import Decimal

from django.db import migrations


def anlegen(apps, schema_editor):
    Nummernkreis = apps.get_model("core", "Nummernkreis")
    Nummernkreis.objects.get_or_create(code="PERSONALVORGANG", defaults={
        "bezeichnung": "Personal – Vertragsstände", "praefix": "PV-", "jahresbezogen": True, "stellen": 5})
    Nummernkreis.objects.get_or_create(code="PERSONALUNTERLAGE", defaults={
        "bezeichnung": "Personalunterlagen", "praefix": "PU-", "jahresbezogen": True, "stellen": 5})
    Arbeitszeitmodell = apps.get_model("personal", "Arbeitszeitmodell")
    if not Arbeitszeitmodell.objects.exists():
        Arbeitszeitmodell.objects.create(code="VZ40", bezeichnung="Vollzeit 40 Stunden",
                                         wochenstunden=Decimal("40"), arbeitstage=Decimal("5"), urlaubstage=30)
        Arbeitszeitmodell.objects.create(code="TZ20", bezeichnung="Teilzeit 20 Stunden",
                                         wochenstunden=Decimal("20"), arbeitstage=Decimal("5"), urlaubstage=30)


class Migration(migrations.Migration):
    dependencies = [("personal", "0002_gobd_trigger"), ("core", "0001_initial")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
