"""Werkzeug- und Vorrichtungsverwaltung (P6 Feature D2).

Einzeln identifizierbare Werkzeuge, Vorrichtungen und Formen mit Stammplatz, Einsatzort, Zustand, Verfügbarkeit und
Reservierung für Fertigungsaufträge. Prüffristen, Wartung und Standzeitzähler bleiben in der Instandhaltung
maßgeblich (Objekt „Werkzeug“ in Wartungsplänen, Zählern, Wartungsaufträgen und Störmeldungen) und werden hier nur
gelesen.
"""
from django.apps import AppConfig


class WerkzeugeConfig(AppConfig):
    name = "apps.werkzeuge"
    label = "werkzeuge"
    verbose_name = "Werkzeug- und Vorrichtungsverwaltung"
    default_auto_field = "django.db.models.BigAutoField"
