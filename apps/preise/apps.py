"""Rechte-Modul „Preise“ (P5 Feature E5) – Preislisten mit Gültigkeit und Mengenstaffeln, Rabattmatrix
(Kunden-/Artikelgruppe), Kundenpreise und Preisauskunft.

* lesen    = Preislisten, Rabattmatrix, Gruppen, Kundenpreise, Preisauskunft und Preisprotokoll ansehen
* anlegen  = Preislisten, Staffelpreise, Rabattregeln, Gruppen und Kundenpreise neu anlegen
* aendern  = „Preise pflegen“: bestehende Preise, Rabatte, Gültigkeiten und Gruppenzuordnungen ändern
* loeschen = Preise, Rabattregeln und Gruppenzuordnungen entfernen

Preise pflegen ist bewusst getrennt vom Erfassen der Belege (Modul ``vertrieb``/``belege``): Vertrieb liest die
Preise, darf sie aber nicht ändern. Jede Änderung landet im unveränderbaren Preisprotokoll (DB-Trigger).
"""
from django.apps import AppConfig


class PreiseConfig(AppConfig):
    name = "apps.preise"
    label = "preise"
    verbose_name = "Preise"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "preise",
        "name": "Preise",
        "beschreibung": "Preislisten mit Gültigkeit und Mengenstaffeln, Rabattmatrix nach Kunden-/Artikelgruppe, "
                        "Kundenpreise, Preisauskunft mit Preisherkunft, Preisprotokoll",
        "icon": "bi-tags",
        "reihenfolge": 22,
        "url_name": "preise:index",
        "geplant": [],
    }

    def ready(self):
        from . import signale

        signale.verbinden()
