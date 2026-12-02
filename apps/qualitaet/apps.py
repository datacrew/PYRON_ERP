"""Rechte-Modul „Lieferantenqualität" (Feature 9).

* lesen     = Lieferantenbewertungen, Kennzahlen, Abweichungen und Protokoll ansehen
* anlegen   = Abweichungen (Lieferantenreklamationen) erfassen
* aendern   = Abweichungen bearbeiten (8D-Felder), an den Lieferanten melden, Maßnahmen dokumentieren
* freigeben = Abweichungen abschließen/wiedereröffnen, Lieferantenstatus (Freigabe/Sperre, verschärfte Prüfung)
              ändern, Bewertungen festschreiben
* loeschen  = Abweichungen stornieren (es wird nie physisch gelöscht)
"""
from django.apps import AppConfig


class QualitaetConfig(AppConfig):
    name = "apps.qualitaet"
    label = "qualitaet"
    verbose_name = "Lieferantenqualität"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "qualitaet",
        "name": "Lieferantenqualität",
        "beschreibung": "Lieferantenbewertung (Termin-, Mengen-, Qualitäts- und Preistreue), A/B/C-Klassen, "
                        "Abweichungen und Reklamationen mit 8D-Maßnahmen, Lieferantensperre",
        "icon": "bi-award",
        "reihenfolge": 42,
        "url_name": "qualitaet:index",
        "geplant": [],
    }

    def ready(self):
        from . import ereignisse  # noqa: F401  QS-Sperre im Wareneingang → Abweichung
