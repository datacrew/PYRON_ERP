"""Rechte-Modul „Schichtplanung – Abwesenheiten" (P6 Feature C3). Die Oberfläche liegt in apps.schichtplanung;
dieses Modul existiert nur für die getrennte Rechtevergabe der Abwesenheitsgründe (Urlaub, Krankheit usw.).

* lesen     = Abwesenheitsliste mit Art und Grund sehen (ohne dieses Recht erscheint im Plan nur „abwesend“)
* anlegen   = Abwesenheiten erfassen bzw. Urlaubsanträge für Mitarbeiter eintragen
* aendern   = beantragte Abwesenheiten bearbeiten und stornieren
* freigeben = Anträge genehmigen oder ablehnen
"""
from django.apps import AppConfig


class SchichtplanungAbwesenheitConfig(AppConfig):
    name = "apps.schichtplanung_abwesenheit"
    label = "schichtplanung_abwesenheit"
    verbose_name = "Schichtplanung – Abwesenheiten"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "schichtplanung_abwesenheit",
        "name": "Schichtplanung – Abwesenheiten",
        "beschreibung": "Urlaub und Abwesenheiten mit Antrag und Genehmigung; Sichtbarkeit der Abwesenheitsgründe",
        "icon": "bi-calendar-x",
        "reihenfolge": 60,
        "url_name": "schichtplanung:abwesenheiten",
        "geplant": [],
    }
