"""Werkzeug- und Vorrichtungsverwaltung (P6 Feature D2).

Einzeln identifizierbare Werkzeuge, Vorrichtungen und Formen mit Stammplatz, Einsatzort, Zustand, Verfügbarkeit und
Reservierung für Fertigungsaufträge. Prüffristen, Wartung und Standzeitzähler bleiben in der Instandhaltung
maßgeblich (Objekt „Werkzeug“ in Wartungsplänen, Zählern, Wartungsaufträgen und Störmeldungen) und werden hier nur
gelesen.

Rechte-Modul „Werkzeugverwaltung“ (Code ``werkzeuge``):

* **lesen**     – Werkzeugliste, Verfügbarkeit, Details mit Prüffristen und Standzeit, Reservierungen, Protokoll
* **anlegen**   – Werkzeuge anlegen, Werkzeuge reservieren
* **aendern**   – Stammdaten ändern, Ausgabe, Umsetzung, Übergabe extern, Rückgabe, Zustand, Reservierungen ändern
                  und stornieren
* **freigeben** – Werkzeuge sperren, entsperren und ausmustern
* **loeschen**  – nicht verwendet: Werkzeuge, Reservierungen und Protokoll werden nie gelöscht
"""
from django.apps import AppConfig


class WerkzeugeConfig(AppConfig):
    name = "apps.werkzeuge"
    label = "werkzeuge"
    verbose_name = "Werkzeug- und Vorrichtungsverwaltung"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "werkzeuge",
        "name": "Werkzeugverwaltung",
        "beschreibung": "Werkzeuge, Vorrichtungen und Formen: Stammplatz, Einsatzort, Zustand, Verfügbarkeit, "
                        "Reservierung für Fertigungsaufträge, Ausgabe und Rückgabe mit lückenlosem Protokoll; "
                        "Prüffristen und Standzeit aus der Instandhaltung",
        "icon": "bi-tools",
        "reihenfolge": 33,
        "url_name": "werkzeuge:index",
        "geplant": [],
    }
