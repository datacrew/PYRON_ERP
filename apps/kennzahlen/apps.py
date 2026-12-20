"""Kennzahlenbibliothek (P6 Feature A1) – zentrale, nachvollziehbare Produktionskennzahlen.

Registry im Code (``registry.py``), keine eigenen Tabellen. Mitarbeiterbezogene Leistungskennzahlen werden bewusst
nicht berechnet (Datenschutz, Mitbestimmung); sie bleiben bei Akkord/Zeiterfassungs-Compliance.
"""
from django.apps import AppConfig


class KennzahlenConfig(AppConfig):
    name = "apps.kennzahlen"
    label = "kennzahlen"
    verbose_name = "Kennzahlen"
    default_auto_field = "django.db.models.BigAutoField"
