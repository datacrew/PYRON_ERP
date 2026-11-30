"""Feature 17: pg_trgm-Extension und Trigramm-Indizes für die Suche in Artikeln und Geschäftspartnern.

Django übersetzt icontains in UPPER(spalte) LIKE UPPER(%s) – die Indizes liegen daher auf UPPER(spalte).
AddIndexConcurrently baut ohne Schreibsperre der Tabelle; dafür darf die Migration nicht atomar laufen.
pg_trgm ist ab PostgreSQL 13 eine „trusted extension": der Datenbank-Eigentümer darf sie ohne Superuser anlegen.
"""
from django.contrib.postgres.indexes import GinIndex, OpClass
from django.contrib.postgres.operations import AddIndexConcurrently, TrigramExtension
from django.db import migrations
from django.db.models.functions import Upper


class Migration(migrations.Migration):
    atomic = False

    dependencies = [("stammdaten", "0004_geschaeftspartner_bic_alter_geschaeftspartner_iban")]

    operations = [
        TrigramExtension(),
        AddIndexConcurrently("artikel", GinIndex(OpClass(Upper("artikelnummer"), name="gin_trgm_ops"),
                                                 name="artikel_nummer_trgm_idx")),
        AddIndexConcurrently("artikel", GinIndex(OpClass(Upper("bezeichnung"), name="gin_trgm_ops"),
                                                 name="artikel_bez_trgm_idx")),
        AddIndexConcurrently("geschaeftspartner", GinIndex(OpClass(Upper("name"), name="gin_trgm_ops"),
                                                           name="partner_name_trgm_idx")),
        AddIndexConcurrently("geschaeftspartner", GinIndex(OpClass(Upper("nummer"), name="gin_trgm_ops"),
                                                           name="partner_nummer_trgm_idx")),
    ]
