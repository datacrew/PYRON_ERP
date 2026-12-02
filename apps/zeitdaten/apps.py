"""Rechte-Modul „Personenbezogene Zeitdaten" (P4 Feature 11). Die Oberfläche liegt in apps.zeiterfassung; dieses
Modul existiert nur für die getrennte Rechtevergabe (Zweckbindung, Mitbestimmung nach § 87 Abs. 1 Nr. 6 BetrVG).

* lesen   = Einzelauswertungen je Mitarbeiter (Verstoßliste mit Namen, Tagesübersicht, Korrekturprotokoll) und –
            nur bei aktiver Betriebsvereinbarung mit dieser Funktion – Leistungsprofile. Jeder Zugriff verlangt einen
            Zweck und wird im Zugriffsprotokoll festgehalten.
"""
from django.apps import AppConfig


class ZeitdatenConfig(AppConfig):
    name = "apps.zeitdaten"
    label = "zeitdaten"
    verbose_name = "Personenbezogene Zeitdaten"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "zeitdaten",
        "name": "Personenbezogene Zeitdaten",
        "beschreibung": "Einzelauswertungen der Arbeitszeit je Mitarbeiter (Verstöße, Tagesübersicht, Korrekturen, "
                        "Leistungsprofile) – nur mit Zweckangabe, jeder Zugriff wird protokolliert",
        "icon": "bi-person-lock",
        "reihenfolge": 54,
        "url_name": "zeiterfassung:verstoesse",
        "geplant": [],
    }
