"""Produktions-Engpassradar (P6 Feature A4).

Rechte-Modul „Engpassradar“ (Code ``engpassradar``): nur **lesen** – das Radar zeigt gefährdete Fertigungsaufträge
mit Ursache (Material, Kapazität, Freigabe, Termin), Datenquelle und Datenstand und verändert keine Daten.
Verweise auf die Datenquellen (Lager, Einkauf, Vertrieb, Änderungswesen, Instandhaltung, Kapazitätsplanung)
erscheinen nur, wenn der Benutzer im jeweiligen Modul lesen darf. Keine eigenen Tabellen, keine Auswertung je Person.
"""
from django.apps import AppConfig


class EngpassradarConfig(AppConfig):
    name = "apps.engpassradar"
    label = "engpassradar"
    verbose_name = "Produktions-Engpassradar"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "engpassradar",
        "name": "Engpassradar",
        "beschreibung": "Gefährdete Fertigungsaufträge früh erkennen: fehlendes Material, Kapazitätskonflikte, offene "
                        "Freigaben und kritische Liefertermine mit Ursache, Datenquelle und Datenstand (nur lesend)",
        "icon": "bi-radar",
        "reihenfolge": 30,
        "url_name": "engpassradar:index",
        "geplant": [],
    }
