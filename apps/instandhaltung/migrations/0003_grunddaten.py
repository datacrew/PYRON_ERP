"""Grunddaten: Nummernkreise „WARTUNG" (WA-) und „STOERUNG" (SM-) (idempotent, bestehende Einträge bleiben).

Der tägliche Zeitplan „Instandhaltung: Wartungsfälligkeiten" kommt über ``apps.jobs.queue.STANDARD_ZEITPLAENE``
(``erp_grunddaten``)."""
from django.db import migrations


def anlegen(apps, schema_editor):
    Nummernkreis = apps.get_model("core", "Nummernkreis")
    Nummernkreis.objects.get_or_create(code="WARTUNG", defaults={"bezeichnung": "Wartungsaufträge", "praefix": "WA-",
                                                                 "jahresbezogen": True, "stellen": 5})
    Nummernkreis.objects.get_or_create(code="STOERUNG", defaults={"bezeichnung": "Störmeldungen", "praefix": "SM-",
                                                                  "jahresbezogen": True, "stellen": 5})


class Migration(migrations.Migration):
    dependencies = [("instandhaltung", "0002_gobd_trigger"), ("core", "0001_initial")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
