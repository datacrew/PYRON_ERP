"""Grunddaten: Versanddienstleister DHL, DPD, UPS, GLS (Adapter „Mock“, Sandbox) und Nummernkreis „SEND“.

Idempotent – bestehende Einträge bleiben unverändert. Die echten Adapter werden erst nach Hinterlegen der
Zugangsdaten unter Paketversand → Dienstleister aktiviert (siehe INSTALLATION.md).
"""
from django.db import migrations

DIENSTLEISTER = [
    ("DHL", "DHL Paket", "V01PAK", "https://www.dhl.de/de/privatkunden/pakete-empfangen/verfolgen.html?piececode={nummer}",
     "31.50", 10),
    ("DPD", "DPD Classic", "Classic", "https://tracking.dpd.de/status/de_DE/parcel/{nummer}", "31.50", 20),
    ("UPS", "UPS Standard", "11", "https://www.ups.com/track?loc=de_DE&tracknum={nummer}", "70.00", 30),
    ("GLS", "GLS Business-Parcel", "PARCEL", "https://gls-group.com/DE/de/paketverfolgung?match={nummer}", "40.00", 40),
]


def anlegen(apps, schema_editor):
    from decimal import Decimal

    Dl = apps.get_model("paketversand", "Versanddienstleister")
    for code, name, produkt, url, maxg, rf in DIENSTLEISTER:
        Dl.objects.get_or_create(code=code, defaults={"name": name, "produkt": produkt, "tracking_url": url,
                                                      "max_gewicht_kg": Decimal(maxg), "reihenfolge": rf,
                                                      "adapter": "MOCK", "sandbox": True})
    Nummernkreis = apps.get_model("core", "Nummernkreis")
    Nummernkreis.objects.get_or_create(code="SEND", defaults={"bezeichnung": "Paketversand – Sendungen",
                                                              "praefix": "SEND-", "jahresbezogen": True, "stellen": 5})


class Migration(migrations.Migration):
    dependencies = [("paketversand", "0002_gobd_trigger"), ("core", "0001_initial")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
