"""Rechte-Modul „Etiketten drucken" (P5 Feature A2).

* lesen     = Formate, Vorlagen, Vorschau (PDF/SVG) und Etikettenprotokoll ansehen
* anlegen   = Etiketten drucken bzw. als PDF/ZPL ausgeben (Druck über das Druckmodul, Recht „druck/anlegen")
* aendern, freigeben, loeschen = (derzeit ohne Funktion)

Das Pflegen von Formaten und Vorlagen (Designer) ist ein eigenes Recht: Modul „etiketten_vorlagen".
"""
from django.apps import AppConfig


class EtikettenConfig(AppConfig):
    name = "apps.etiketten"
    label = "etiketten"
    verbose_name = "Etiketten"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "etiketten",
        "name": "Etiketten drucken",
        "beschreibung": "Artikel-, Lagerplatz-, Chargen-/Seriennummern-, Wareneingangs- und Packstück-Etiketten "
                        "aus Vorlagen drucken (PDF über CUPS, ZPL für Zebra-Drucker); lückenloses Etikettenprotokoll",
        "icon": "bi-tag",
        "reihenfolge": 93,
        "url_name": "etiketten:index",
        "geplant": [],
    }
