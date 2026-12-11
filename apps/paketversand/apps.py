"""Rechte-Modul „Paketversand" (P5 Feature E1) – Versanddienstleister (DHL, DPD, UPS, GLS) und Versandetiketten.

* lesen    = Sendungen, Packstücke, Sendungsverfolgung und Protokoll ansehen; Versandetikett herunterladen
* anlegen  = Sendung aus einem Lieferschein anlegen (Packstücke, Etikett), Etikett drucken, Status abfragen
* aendern  = Versanddienstleister und verschlüsselte Zugangsdaten pflegen
* loeschen = Sendung beim Dienstleister stornieren (es wird nie physisch gelöscht)
"""
from django.apps import AppConfig


class PaketversandConfig(AppConfig):
    name = "apps.paketversand"
    label = "paketversand"
    verbose_name = "Paketversand"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "paketversand",
        "name": "Paketversand",
        "beschreibung": "Versanddienstleister DHL, DPD, UPS und GLS über austauschbare Adapter (Mock/Sandbox als "
                        "Standard): Sendung aus dem Lieferschein, Packstücke, Versandetikett als PDF/ZPL, Druck, "
                        "Sendungsverfolgung und Storno mit unveränderbarem Protokoll",
        "icon": "bi-box-seam",
        "reihenfolge": 25,
        "url_name": "paketversand:index",
        "geplant": [],
    }

    def ready(self):
        from django.conf import settings

        if "apps.druck" in settings.INSTALLED_APPS:
            from . import druckquellen

            druckquellen.registrieren()
