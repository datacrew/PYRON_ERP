"""Energie- und Medienverbrauch (P6 Feature D6).

Verbrauch von Strom, Gas, Wasser, Druckluft, Wärme und weiteren Medien wird zunächst **manuell** je
Fertigungsauftrag, Arbeitsplatz oder Anlage erfasst – mit Einheit, Datenquelle (Zählerablesung, Messgerät,
Versorgerrechnung, Berechnung, Schätzung) und Zuordnungsmethode. Schätzungen und Berechnungen sind immer als
**Schätzung** gekennzeichnet und tragen ihre Grundlage. Automatische Messwerte (MES/OPC UA) sind als spätere
Ergänzung vorgesehen (Datenquelle „Automatische Messung", externe Kennung je Messstelle).

Rechte-Modul „Energie & Medien" (Code ``energie``):

* **lesen**     – Erfassungen, Auswertung, Medien, Messstellen und Protokoll ansehen
* **anlegen**   – Verbrauch erfassen (Menge, Zählerablesung, Berechnung) und auf Fertigungsaufträge aufteilen
* **aendern**   – Medien und Messstellen anlegen und pflegen
* **loeschen**  – Erfassungen stornieren (mit Grund; nie physisch löschen)
* **freigeben** – nicht verwendet
"""
from django.apps import AppConfig


class EnergieConfig(AppConfig):
    name = "apps.energie"
    label = "energie"
    verbose_name = "Energie & Medien"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "energie",
        "name": "Energie & Medien",
        "beschreibung": "Energie- und Medienverbrauch (Strom, Gas, Wasser, Druckluft, Wärme ...) je "
                        "Fertigungsauftrag, Arbeitsplatz oder Anlage erfassen – mit Einheit, Datenquelle, "
                        "Zuordnungsmethode und Kennzeichnung von Schätzungen; Aufteilung auf Aufträge und Auswertung",
        "icon": "bi-lightning-charge",
        "reihenfolge": 36,
        "url_name": "energie:index",
        "geplant": [],
    }
