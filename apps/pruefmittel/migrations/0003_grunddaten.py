"""Grunddaten: Nummernkreise für Prüfmittel (PM-), Kalibriernachweise (KAL-), 8D-Reports (8D-) und
Erstmusterprüfberichte (EMPB-) (idempotent, bestehende Einträge bleiben).

Der tägliche Zeitplan „Prüfmittel: Kalibrierfälligkeiten" kommt über ``apps.jobs.queue.STANDARD_ZEITPLAENE``."""
from django.db import migrations

KREISE = (
    ("PRUEFMITTEL", "Prüfmittel", "PM-", False, 5),
    ("KALIBRIERUNG", "Kalibriernachweise", "KAL-", True, 5),
    ("ACHTD", "8D-Reports", "8D-", True, 4),
    ("EMPB", "Erstmusterprüfberichte", "EMPB-", True, 4),
)


def anlegen(apps, schema_editor):
    Nummernkreis = apps.get_model("core", "Nummernkreis")
    for code, bezeichnung, praefix, jahresbezogen, stellen in KREISE:
        Nummernkreis.objects.get_or_create(code=code, defaults={
            "bezeichnung": bezeichnung, "praefix": praefix, "jahresbezogen": jahresbezogen, "stellen": stellen})


class Migration(migrations.Migration):
    dependencies = [("pruefmittel", "0002_gobd_trigger"), ("core", "0001_initial")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
