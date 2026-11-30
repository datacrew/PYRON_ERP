"""Feature 17: Indizes für Buchungsjournal, Kontensalden und offene Posten (nach EXPLAIN auf Lastdaten).

- buchung_datum_desc_idx: Sortierung des Journals (-belegdatum, -id) ohne Sortierung aller Buchungen
- buchung_erfasst_idx: partiell, nur nicht festgeschriebene Buchungen (Zählung im Dashboard/Fibu-Start)
- buchung_quelle_idx: Quellenfilter (Loose Index Scan statt DISTINCT über alle Buchungen)
- bzeile_konto_saldo_idx: Kontosalden als Index-Only-Scan (INCLUDE soll, haben)
- op_offen_faellig_idx: partiell, nur offene Posten (offen <> 0), sortiert nach Fälligkeit
Indizes ändern keine Daten – GoBD-Trigger und Hash-Kette bleiben unberührt.
"""
from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    atomic = False

    dependencies = [("fibu", "0004_skonto_eingangsrechnung")]

    operations = [
        AddIndexConcurrently("buchung", models.Index(fields=["-belegdatum", "-id"], name="buchung_datum_desc_idx")),
        AddIndexConcurrently("buchung", models.Index(fields=["status"], name="buchung_erfasst_idx",
                                                     condition=models.Q(status="ERFASST"))),
        AddIndexConcurrently("buchung", models.Index(fields=["quelle"], name="buchung_quelle_idx")),
        AddIndexConcurrently("buchungszeile", models.Index(fields=["konto"], include=["soll", "haben"],
                                                           name="bzeile_konto_saldo_idx")),
        AddIndexConcurrently("offenerposten", models.Index(fields=["art", "faellig_am"], name="op_offen_faellig_idx",
                                                           condition=~models.Q(offen=0))),
    ]
