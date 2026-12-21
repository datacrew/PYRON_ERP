"""Grunddaten Schichtplanung (idempotent, bestehende Daten bleiben unverändert):

* Nummernkreis „SCHICHTPLAN“ (SP-), jahresbezogen, für Schichtpläne und ihre Versionen.
* Beispiel-Schichtmodelle (nur, wenn noch keines existiert und die Schichten F/S/N aus dem Schichtübergabebuch
  vorhanden sind), anpassbar unter Schichtplanung → Grunddaten → Schichtmodelle:
  „F5“ Tagdienst Früh Mo–Fr, „WS2“ Wechselschicht Früh/Spät im Zweiwochenrhythmus, „3S“ Dreischicht
  Früh/Spät/Nacht im Dreiwochenrhythmus (Mo–Fr). Tag 1 der Folge ist der „Gültig ab“-Tag der Zuordnung –
  für einen Wochenrhythmus einen Montag wählen.
"""
from django.db import migrations

WOCHE = "{0},{0},{0},{0},{0},-,-"
MODELLE = [
    ("F5", "Tagdienst Früh (Mo–Fr)", WOCHE.format("F"), {"F"}),
    ("WS2", "Wechselschicht Früh/Spät (2 Wochen)", WOCHE.format("F") + "," + WOCHE.format("S"), {"F", "S"}),
    ("3S", "Dreischicht Früh/Spät/Nacht (3 Wochen, Mo–Fr)",
     ",".join(WOCHE.format(c) for c in "FSN"), {"F", "S", "N"}),
]


def anlegen(apps, schema_editor):
    Nummernkreis = apps.get_model("core", "Nummernkreis")
    Nummernkreis.objects.get_or_create(code="SCHICHTPLAN", defaults={
        "bezeichnung": "Schichtpläne", "praefix": "SP-", "jahresbezogen": True, "stellen": 5})
    Schichtmodell = apps.get_model("schichtplanung", "Schichtmodell")
    Schicht = apps.get_model("schichtbuch", "Schicht")
    if Schichtmodell.objects.exists():
        return
    vorhanden = set(Schicht.objects.values_list("code", flat=True))
    for code, bez, folge, benoetigt in MODELLE:
        if benoetigt <= vorhanden:
            Schichtmodell.objects.create(code=code, bezeichnung=bez, folge=folge,
                                         bemerkung="Beispiel aus den Grunddaten – bitte an den Betrieb anpassen.")


class Migration(migrations.Migration):
    dependencies = [("schichtplanung", "0002_gobd_trigger"), ("core", "0001_initial"),
                    ("schichtbuch", "0003_grunddaten")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
