"""Grunddaten Ausschussanalyse (idempotent): Standard-Fehlerkatalog mit Fehlerarten je Ausschussgrund.

Bestehende Fehlerarten (gleicher Code) bleiben unverändert; der Katalog kann danach frei ergänzt, umbenannt oder
deaktiviert werden (siehe docs/Ausschussanalyse.md).
"""
from django.db import migrations

KATALOG = [
    # (Code, Bezeichnung, Grund, Reihenfolge)
    ("MAT-RISS", "Materialriss / Lunker / Einschlüsse", "MATERIAL", 10),
    ("MAT-FALSCH", "Falscher Werkstoff / falsche Abmessung des Rohmaterials", "MATERIAL", 20),
    ("MAT-OBERFL", "Oberflächenfehler am Rohmaterial (Rost, Walzfehler)", "MATERIAL", 30),
    ("MASS-UEBER", "Maß außerhalb Toleranz – Übermaß", "MASS", 10),
    ("MASS-UNTER", "Maß außerhalb Toleranz – Untermaß", "MASS", 20),
    ("MASS-FORM", "Form- / Lagetoleranz nicht eingehalten", "MASS", 30),
    ("BEA-GRAT", "Grat / Kantenfehler", "BEARBEITUNG", 10),
    ("BEA-OBERFL", "Oberfläche / Rauheit nicht i. O.", "BEARBEITUNG", 20),
    ("BEA-FEHLT", "Bearbeitung fehlt oder unvollständig", "BEARBEITUNG", 30),
    ("BEA-WERKZ", "Werkzeugbruch / Werkzeugverschleiß", "BEARBEITUNG", 40),
    ("EIN-ERST", "Einricht- und Erstteile", "EINRICHTEN", 10),
    ("EIN-PROG", "Programm- / Parameterfehler beim Einrichten", "EINRICHTEN", 20),
    ("BES-TRANS", "Transport- / Handlingschaden", "BESCHAEDIGUNG", 10),
    ("BES-KRATZ", "Kratzer / Druckstellen", "BESCHAEDIGUNG", 20),
    ("SON-SONST", "Sonstiger Fehler (im Befund beschreiben)", "SONSTIGES", 10),
]


def anlegen(apps, schema_editor):
    Fehlerart = apps.get_model("ausschuss", "Fehlerart")
    for code, bezeichnung, grund, reihenfolge in KATALOG:
        Fehlerart.objects.get_or_create(code=code, defaults={"bezeichnung": bezeichnung, "grund": grund,
                                                             "reihenfolge": reihenfolge})


class Migration(migrations.Migration):
    dependencies = [("ausschuss", "0002_trigger")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
