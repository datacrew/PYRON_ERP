"""Benachrichtigungszentrale (P6 Feature D3).

Bündelt Hinweise zu Fehlteilen, Freigaben, Wartungen, Störungen, Werkzeugen, Prüfmitteln, Qualifikationen,
Vertragsfristen und zugewiesenen Schichtbuch-Einträgen je Benutzer – jeweils nur aus Quellmodulen, für die der
Benutzer das nötige Recht hat. Inhalte werden live aus den Quellmodulen abgeleitet (keine Doppelführung); erledigte
Vorgänge werden automatisch erkannt, die Zuständigkeit (zuständig/verantwortlich/Genehmiger) wird angezeigt.
"""
from django.apps import AppConfig


class BenachrichtigungenConfig(AppConfig):
    name = "apps.benachrichtigungen"
    label = "benachrichtigungen"
    verbose_name = "Benachrichtigungszentrale"
    default_auto_field = "django.db.models.BigAutoField"
