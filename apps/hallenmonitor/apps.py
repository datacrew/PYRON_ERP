"""Konfigurierbare Produktions-Dashboards / Hallenmonitore (P6 Feature A2).

Rechte-Modul „Produktions-Dashboards" (Code ``hallenmonitor``):

* **lesen**     – Hallenmonitore anzeigen (Vollbild, automatische Aktualisierung)
* **anlegen**   – Produktionslinien, Monitore, Vorlagen und Arbeitsanweisungen anlegen
* **aendern**   – Entwurf bearbeiten (Widgets, Layout, Filter, Schwellenwerte, Intervall) und Vorschau
* **freigeben** – Entwurf freigeben bzw. eine frühere freigegebene Version wiederherstellen
* **loeschen**  – Linien, Monitore, Vorlagen und Arbeitsanweisungen löschen

Jedes Widget verlangt zusätzlich das Leserecht seines Quellmoduls (z. B. Instandhaltung für Wartungshinweise).
Kennzahlen kommen ausschließlich aus der Kennzahlenbibliothek (``apps.kennzahlen``, A1). Personenbezogene Daten
(Mitarbeiternamen, Leistungsgrade) zeigt der Hallenmonitor bewusst nicht an.
"""
from django.apps import AppConfig


class HallenmonitorConfig(AppConfig):
    name = "apps.hallenmonitor"
    label = "hallenmonitor"
    verbose_name = "Produktions-Dashboards"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "hallenmonitor",
        "name": "Produktions-Dashboards",
        "beschreibung": "Hallenmonitore je Produktionslinie: laufender und nächster Auftrag, Soll/Ist, Fortschritt, "
                        "Materialhinweise, Arbeitsanweisungen, fällige Prüfungen und Wartungen; Konfiguration mit "
                        "Vorschau, Freigabe und Versionen",
        "icon": "bi-display",
        "reihenfolge": 28,
        "url_name": "hallenmonitor:index",
        "geplant": [],
    }
