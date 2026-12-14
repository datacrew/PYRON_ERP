"""Grunddaten: Nummernkreis für Verträge (V-JJJJ-0001, jahresbezogen) und Standard-Vertragsarten
(idempotent, bestehende Einträge bleiben)."""
from django.db import migrations

VERTRAGSARTEN = [
    ("RAHMEN", "Rahmenvertrag", "", 10),
    ("LIEFER", "Liefervertrag", "LIEFERANT", 20),
    ("KUNDE", "Kunden-/Liefervereinbarung", "KUNDE", 30),
    ("WARTUNG", "Wartungs-/Servicevertrag", "", 40),
    ("DIENST", "Dienstleistungsvertrag", "", 50),
    ("LIZENZ", "Software/Lizenz/SaaS", "LIEFERANT", 60),
    ("MIETE", "Miete/Pacht/Leasing", "SONSTIG", 70),
    ("VERSICHERUNG", "Versicherung", "SONSTIG", 80),
    ("NDA", "Geheimhaltungsvereinbarung (NDA)", "", 90),
    ("SONSTIG", "Sonstiger Vertrag", "", 100),
]


def anlegen(apps, schema_editor):
    Nummernkreis = apps.get_model("core", "Nummernkreis")
    Nummernkreis.objects.get_or_create(code="VERTRAG", defaults={
        "bezeichnung": "Verträge", "praefix": "V-", "jahresbezogen": True, "stellen": 4})
    Vertragsart = apps.get_model("vertraege", "Vertragsart")
    for code, bezeichnung, typ, sortierung in VERTRAGSARTEN:
        Vertragsart.objects.get_or_create(code=code, defaults={
            "bezeichnung": bezeichnung, "typ": typ, "sortierung": sortierung})


class Migration(migrations.Migration):
    dependencies = [("vertraege", "0002_gobd_trigger"), ("core", "0001_initial")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
