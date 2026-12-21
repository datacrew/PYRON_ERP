"""KI-Anbieteranbindung (P6 Feature B1).

Optionale, durch die Administration konfigurierbare Anbindung von KI-Diensten (Ollama lokal, OpenAI bzw.
OpenAI-kompatible Dienste, Azure OpenAI) hinter einer gemeinsamen Schnittstelle (``apps.ki.dienste.anfragen``).
Die ERP-Grundfunktionen hängen nicht davon ab: ohne Anbieter, bei abgeschalteter KI (``ERP_KI_AKTIV=0``) oder bei
einem Anbieterausfall arbeitet das ERP unverändert weiter.

Rechte-Modul „KI-Anbindung" (Code ``ki``):

* **lesen**     – Anbieter, Datenkategorien-Freigaben und Übermittlungsprotokoll ansehen
* **freigeben** – Anbieter einrichten, Zugangsdaten hinterlegen, Verbindung testen, freigeben und deaktivieren
* **loeschen**  – Anbieter löschen (bereits protokollierte Anbieter werden stattdessen deaktiviert)
"""
from django.apps import AppConfig


class KiConfig(AppConfig):
    name = "apps.ki"
    label = "ki"
    verbose_name = "KI-Anbindung"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "ki",
        "name": "KI-Anbindung",
        "beschreibung": "Optionale KI-Dienste (Ollama lokal, OpenAI, Azure OpenAI): Anbieter einrichten, testen, "
                        "freigeben und deaktivieren; Freigabe der Datenkategorien je Anbieter und "
                        "Übermittlungsprotokoll ohne Inhalte",
        "icon": "bi-robot",
        "reihenfolge": 89,
        "url_name": "ki:index",
        "geplant": [],
    }
