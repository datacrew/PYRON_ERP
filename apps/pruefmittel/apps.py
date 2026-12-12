"""Rechte-Modul „Prüfmittel & QS-Dokumentation" (P5 Feature E6) – Prüfmittelverwaltung mit Kalibrierung, 8D-Reports
und Erstmusterprüfberichte (EMPB).

* lesen     = Übersicht, Prüfmittel, Kalibriernachweise, 8D-Reports, EMPB, Protokoll, PDF-Berichte
* anlegen   = Kalibrierung erfassen (Nachweis), 8D-Report und EMPB anlegen
* aendern   = Prüfmittel pflegen, offene 8D-Reports/EMPB bearbeiten (Disziplinen, Merkmale, Messwerte),
              8D-Status vor/zurück, Fälligkeitsprüfung starten
* freigeben = 8D-Report abschließen (D8), EMPB entscheiden (freigegeben / bedingt / abgelehnt),
              Prüfmittel sperren/entsperren – jeweils mit SHA-256 festgeschrieben
* loeschen  = Prüfmittel ausmustern, 8D-Report bzw. EMPB stornieren

Standardprofile: Qualitätsbeauftragter (alle), Leitung (lesen, freigeben), Sachbearbeiter Einkauf (alle),
Fertigungsleitung (lesen, anlegen, ändern), Produktion/Lagerist (lesen, anlegen); „Nur Lesen" liest.
"""
from django.apps import AppConfig


class PruefmittelConfig(AppConfig):
    name = "apps.pruefmittel"
    label = "pruefmittel"
    verbose_name = "Prüfmittel & QS-Dokumentation"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "pruefmittel",
        "name": "Prüfmittel & QS-Dokumentation",
        "beschreibung": "Prüfmittelverwaltung mit Kalibrierintervallen, Fälligkeitswarnung und unveränderbaren "
                        "Kalibriernachweisen, 8D-Reports mit Verknüpfung zu Lieferanten- und Kundenreklamationen, "
                        "Erstmusterprüfberichte mit Merkmalen, Toleranzen und PDF-Berichten",
        "icon": "bi-rulers",
        "reihenfolge": 43,
        "url_name": "pruefmittel:index",
        "dashboard": "apps.pruefmittel.views.dashboard_hinweise",
        "geplant": [],
    }
