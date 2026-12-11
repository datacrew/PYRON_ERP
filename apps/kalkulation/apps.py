"""Rechte-Modul „Kalkulation“ (P5 Feature D1) – BAB, Zuschlags-/Stundensätze, Vor- und Angebotskalkulation.

* lesen     = BAB-Perioden, Sätze, Kalkulationen und Soll/Ist-Vergleich ansehen
* anlegen   = Kalkulation erstellen/neu berechnen, BAB-Periode anlegen und berechnen (nur Entwurf)
* aendern   = Sätze und Grundlagen pflegen: Kostenstellen, Kostenarten, Verteilungsschlüssel, Leistungsbeziehungen,
              Zuschlags- und Stundensätze, zusätzliche Kosten einer BAB-Periode
* freigeben = BAB-Periode abschließen (Prüfsumme, gesperrt), Sätze aus dem BAB übernehmen, Kalkulation festschreiben
* loeschen  = Entwürfe (Kalkulation, BAB-Periode) löschen

„Kalkulation lesen“ ist damit getrennt von „Sätze pflegen“ (aendern). Standardprofile: Buchhaltung (Controlling)
alle Rechte, Leitung lesen/freigeben, Vertrieb lesen/anlegen (Angebotskalkulation), Produktion und Einkauf lesen.
"""
from django.apps import AppConfig


class KalkulationConfig(AppConfig):
    name = "apps.kalkulation"
    label = "kalkulation"
    verbose_name = "Kalkulation"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "kalkulation",
        "name": "Kalkulation",
        "beschreibung": "Betriebsabrechnungsbogen mit Umlage (Stufenleiter-/Gleichungsverfahren), Zuschlagssätze "
                        "MGK/FGK/VwGK/VtGK, Stundensätze je Arbeitsplatz, Vor- und Angebotskalkulation, "
                        "Soll/Ist-Vergleich mit der Nachkalkulation",
        "icon": "bi-calculator",
        "reihenfolge": 26,
        "url_name": "kalkulation:index",
        "geplant": [],
    }
