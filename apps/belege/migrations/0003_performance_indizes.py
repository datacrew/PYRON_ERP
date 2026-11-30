"""Feature 17: Indizes für Belegliste (Sortierung, Filter Belegart/Status/Datum) und Trigramm-Suche.

Grundlage: EXPLAIN (ANALYZE, BUFFERS) auf Lastdaten, siehe docs/PERFORMANCE.md. Nicht atomar wegen
AddIndexConcurrently (keine Schreibsperre auf belege_beleg während des Aufbaus).
"""
from django.contrib.postgres.indexes import GinIndex, OpClass
from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models
from django.db.models.functions import Upper


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("belege", "0002_gobd_trigger"),
        ("stammdaten", "0005_trigramm_indizes"),  # legt die Extension pg_trgm an
    ]

    operations = [
        AddIndexConcurrently("beleg", models.Index(fields=["-belegdatum", "-id"], name="beleg_datum_desc_idx")),
        AddIndexConcurrently("beleg", models.Index(fields=["belegart", "status", "-belegdatum"],
                                                   name="beleg_art_status_datum_idx")),
        AddIndexConcurrently("beleg", GinIndex(OpClass(Upper("nummer"), name="gin_trgm_ops"),
                                               name="beleg_nummer_trgm_idx")),
        AddIndexConcurrently("beleg", GinIndex(OpClass(Upper("betreff"), name="gin_trgm_ops"),
                                               name="beleg_betreff_trgm_idx")),
    ]
