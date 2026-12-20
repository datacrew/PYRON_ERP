"""Kennzahlenbibliothek (P6 Feature A1) – zentrale, nachvollziehbare Produktionskennzahlen.

Rechte-Modul „Kennzahlen“: nur „lesen“ (Kennzahlenseite, REST-API ``/api/v1/kennzahlen/``). Standardprofile:
Leitung, Produktion, Fertigungsleitung, Qualitätsbeauftragter, Arbeitsvorbereitung, Buchhaltung, Nur Lesen und
Administrator.

Registry im Code (``registry.py``), keine eigenen Tabellen. Mitarbeiterbezogene Leistungskennzahlen werden bewusst
nicht berechnet (Datenschutz, Mitbestimmung); sie bleiben bei Akkord/Zeiterfassungs-Compliance.
"""
from django.apps import AppConfig


class KennzahlenConfig(AppConfig):
    name = "apps.kennzahlen"
    label = "kennzahlen"
    verbose_name = "Kennzahlen"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "kennzahlen",
        "name": "Kennzahlen",
        "beschreibung": "Zentrale Kennzahlenbibliothek: Auftragsfortschritt, Ausschussquote, Termintreue und "
                        "Durchlaufzeit mit Definition, Datenstand und Status; Probeberechnung mit Filtern",
        "icon": "bi-speedometer2",
        "reihenfolge": 27,
        "url_name": "kennzahlen:index",
        "geplant": [],
    }

    def ready(self):
        from . import signals  # noqa: F401
