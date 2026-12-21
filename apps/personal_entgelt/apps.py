"""Rechte-Modul „Personal – Entgeltdaten" (P6 Feature C1). Die Oberfläche liegt in apps.personal; dieses Modul
existiert nur für die getrennte Rechtevergabe der besonders sensiblen Entgeltangaben.

* lesen   = Lohngruppe, Entgeltart, Stundenlohn und Monatsgehalt in Personalakte, Vertragsverlauf, Stichtagsabfrage
            und Änderungsprotokoll sehen (ohne dieses Recht werden die Werte ausgeblendet bzw. maskiert)
* aendern = Entgeltangaben in Vertragsänderungen erfassen (ohne dieses Recht werden sie vom Vorgängerstand
            übernommen)
"""
from django.apps import AppConfig


class PersonalEntgeltConfig(AppConfig):
    name = "apps.personal_entgelt"
    label = "personal_entgelt"
    verbose_name = "Personal – Entgeltdaten"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "personal_entgelt",
        "name": "Personal – Entgeltdaten",
        "beschreibung": "Sichtbarkeit und Pflege von Lohngruppe, Stundenlohn und Monatsgehalt in den Personalakten "
                        "(Mindestlohnprüfung gegen ERP_MINDESTLOHN)",
        "icon": "bi-cash-coin",
        "reihenfolge": 56,
        "url_name": "personal:index",
        "geplant": [],
    }
