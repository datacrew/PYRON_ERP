"""Rechte-Modul „Retouren (RMA)" (P5 Feature B1) – Anlegen, Genehmigen und Entscheiden sind getrennt.

* lesen     = Retouren, Positionen, Protokoll, Auswertung ansehen; RMA-Beleg/Retourenschein als PDF
* anlegen   = RMA-Antrag erfassen, Wareneingang der Retoure buchen, Prüfbefund erfassen
* freigeben = Antrag genehmigen bzw. ablehnen (optional über eine Freigabekette „rma.genehmigung")
* aendern   = Entscheidung je Position (Lagerbuchung, Regress) und Erledigung (Gutschrift, Ersatzlieferung,
              Reparatur, Ablehnung)
* loeschen  = Retoure stornieren (nur vor dem Wareneingang; es wird nie physisch gelöscht)
"""
from django.apps import AppConfig


class RmaConfig(AppConfig):
    name = "apps.rma"
    label = "rma"
    verbose_name = "Retouren (RMA)"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "rma",
        "name": "Retouren (RMA)",
        "beschreibung": "Kundenreklamationen: RMA-Antrag, Genehmigung, Retouren-Wareneingang in den Sperrbestand, "
                        "Prüfung mit Entscheidung je Position, Gutschrift/Ersatz/Reparatur, Lieferanten-Regress, "
                        "Rückgabequote und Gründe",
        "icon": "bi-arrow-return-left",
        "reihenfolge": 24,
        "url_name": "rma:index",
        "geplant": [],
    }

    def ready(self):
        from django.conf import settings

        if "apps.druck" in settings.INSTALLED_APPS:
            from . import druckquellen

            druckquellen.registrieren()
        if "apps.workflows" in settings.INSTALLED_APPS:
            from . import prozesse

            prozesse.registrieren()
