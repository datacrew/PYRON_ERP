"""Ausschuss- und Nacharbeitsanalyse (P6 Feature D1).

Auswertung von Ausschuss und Nacharbeit nach Artikel, Produktionslinie, Arbeitsplatz, Auftrag, Grund, Fehlerart und
Zeitraum. Einzige Mengenquelle sind die Rückmeldungen der Fertigung (``produktion.Rueckmeldung``) – das Modul
speichert keine eigenen Mengen (keine Doppelführung). Ergänzt werden ein Fehlerkatalog (Fehlerarten unterhalb der
festen Ausschussgründe der Rückmeldung) und Befunde je Rückmeldung (Fehlerart, Ursache, Maßnahme, Verknüpfung mit
8D-Report bzw. Lieferantenreklamation). Keine Auswertungen je Person.
"""
from django.apps import AppConfig


class AusschussConfig(AppConfig):
    name = "apps.ausschuss"
    label = "ausschuss"
    verbose_name = "Ausschuss- und Nacharbeitsanalyse"
    default_auto_field = "django.db.models.BigAutoField"
