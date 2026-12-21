"""Grunddaten Qualifikationen (idempotent, bestehende Daten bleiben unverändert):

* Nummernkreise „QUALINACHWEIS" (QN-) für freigegebene Nachweise und „SCHULUNG" (SCH-) für Schulungen und
  Unterweisungen, jahresbezogen.
* Beispielkatalog (nur, wenn noch keine Qualifikation existiert), anpassbar unter Qualifikationen → Grunddaten:
  jährliche Arbeitsschutz-Unterweisung (12 Monate), Ersthelfer (24 Monate), Flurförderzeuge/Stapler
  (Fahrausweis unbefristet, jährliche Unterweisung separat), Brandschutzhelfer (36 Monate). Die Fristen sind übliche
  Richtwerte – maßgeblich sind Gefährdungsbeurteilung und Vorgaben der Berufsgenossenschaft.
"""
from django.db import migrations

KATALOG = [
    ("UW-ARBSCH", "Unterweisung Arbeitsschutz (jährlich)", "UNTERWEISUNG", 12, 30),
    ("EH", "Ersthelfer/in", "QUALIFIKATION", 24, 60),
    ("STAPLER", "Fahrausweis Flurförderzeuge (Stapler)", "BERECHTIGUNG", None, 60),
    ("UW-STAPLER", "Unterweisung Flurförderzeuge (jährlich)", "UNTERWEISUNG", 12, 30),
    ("BSH", "Brandschutzhelfer/in", "QUALIFIKATION", 36, 60),
]


def anlegen(apps, schema_editor):
    Nummernkreis = apps.get_model("core", "Nummernkreis")
    Nummernkreis.objects.get_or_create(code="QUALINACHWEIS", defaults={
        "bezeichnung": "Qualifikationsnachweise", "praefix": "QN-", "jahresbezogen": True, "stellen": 5})
    Nummernkreis.objects.get_or_create(code="SCHULUNG", defaults={
        "bezeichnung": "Schulungen und Unterweisungen", "praefix": "SCH-", "jahresbezogen": True, "stellen": 5})
    Qualifikation = apps.get_model("qualifikationen", "Qualifikation")
    if not Qualifikation.objects.exists():
        for code, bez, art, monate, vorlauf in KATALOG:
            Qualifikation.objects.create(code=code, bezeichnung=bez, art=art, gueltigkeit_monate=monate,
                                         vorlauf_tage=vorlauf)


class Migration(migrations.Migration):
    dependencies = [("qualifikationen", "0002_gobd_trigger"), ("core", "0001_initial")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
