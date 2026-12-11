"""Rechte-Modul „Intrastat“ (P5 Feature C2) – Statistikmeldung über den innergemeinschaftlichen Warenverkehr.

* lesen     = Übersicht mit Schwellenprüfung, Meldungen, Positionen, Vorgänge, Exportdateien herunterladen
* anlegen   = Monatsmeldung bzw. Berichtigungsmeldung erzeugen und Daten neu erfassen (nur Entwurf)
* aendern   = Merkmale einer Position korrigieren, Position entfernen (nur Entwurf); Einstellungen pflegen
* freigeben = Meldung abschließen: Exportdateien erzeugen, archivieren und mit SHA-256 festschreiben (GoBD)
* loeschen  = Entwurf verwerfen (abgeschlossene Meldungen sind unlöschbar)

Standardprofile: Buchhaltung alle Rechte, Leitung lesen/freigeben, Einkauf und Vertrieb lesen.
"""
from django.apps import AppConfig


class IntrastatConfig(AppConfig):
    name = "apps.intrastat"
    label = "intrastat"
    verbose_name = "Intrastat"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "intrastat",
        "name": "Intrastat",
        "beschreibung": "Intrastat-Monatsmeldungen Eingang/Versendung aus Wareneingang und Lieferschein: "
                        "Schwellenprüfung, Plausibilitätsprüfung, Export INSTAT/XML und CSV für IDEV, "
                        "GoBD-Archiv mit Prüfsumme, Berichtigungsmeldungen",
        "icon": "bi-bar-chart-steps",
        "reihenfolge": 25,
        "url_name": "intrastat:index",
        "geplant": [],
    }
