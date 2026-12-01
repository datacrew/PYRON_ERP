"""Datenübernahme in den Lieferantenkatalog: bevorzugte Lieferanten aus den Lagerdaten (als Hauptlieferant mit
Einkaufspreis und Wiederbeschaffungszeit) sowie weitere Lieferant/Artikel-Paare aus Bestellungen (letzter Preis,
letzte Lieferanten-Artikelnummer). Bestehende Daten werden nicht verändert; Rückweg ohne Aktion."""
from django.db import migrations


def uebernehmen(apps, schema_editor):
    from apps.einkauf.katalog import aus_bestand_uebernehmen

    aus_bestand_uebernehmen(apps.get_model("einkauf", "Lieferantenartikel"), apps.get_model("lager", "ArtikelLager"),
                            apps.get_model("einkauf", "BestellPosition"))


class Migration(migrations.Migration):

    dependencies = [
        ("einkauf", "0003_lieferantenkatalog"),
        ("lager", "0002_journal_trigger"),
    ]

    operations = [migrations.RunPython(uebernehmen, migrations.RunPython.noop)]
