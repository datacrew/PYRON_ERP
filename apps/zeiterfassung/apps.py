"""Rechte-Modul „Zeiterfassung & Compliance" (P4 Feature 11: Betriebsrat & Zeiterfassungs-Compliance).

* lesen     = aggregierte/anonymisierte Compliance-Auswertung (ArbZG-Verstöße je Regel und Lohngruppe ab
              Mindestgruppengröße), Betriebsvereinbarungen, Zugriffs- und Löschprotokoll, Export für den Betriebsrat
* anlegen   = ArbZG-Prüflauf starten, Betriebsvereinbarung als Entwurf anlegen
* aendern   = Entwürfe von Betriebsvereinbarungen bearbeiten, Verstöße bewerten (Stellungnahme, „begründet")
* freigeben = Betriebsvereinbarung in Kraft setzen bzw. beenden
* loeschen  = Löschlauf nach Aufbewahrungsfristen manuell starten

Personenbezogene Einzelauswertungen (Verstoßliste mit Namen, Tagesübersicht je Mitarbeiter, Korrekturprotokoll,
Leistungsprofile) liegen bewusst im getrennten Rechte-Modul „zeitdaten" – jeder Zugriff wird protokolliert.
Die eigenen Zeiten sieht jeder Benutzer mit verknüpftem Mitarbeiter ohne weiteres Recht („Meine Arbeitszeiten").
"""
from django.apps import AppConfig


class ZeiterfassungConfig(AppConfig):
    name = "apps.zeiterfassung"
    label = "zeiterfassung"
    verbose_name = "Zeiterfassung & Compliance"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "zeiterfassung",
        "name": "Zeiterfassung & Compliance",
        "beschreibung": "Arbeitszeitgesetz-Prüfung der Stempelzeiten (Höchstarbeitszeit, Ruhezeit, Pausen, Sonn- und "
                        "Feiertagsarbeit), Betriebsvereinbarung mit aktivierten Funktionen, anonymisierte Auswertung "
                        "und Export für den Betriebsrat, Zugriffsprotokoll, Korrekturprotokoll und Löschfristen",
        "icon": "bi-shield-check",
        "reihenfolge": 53,
        "url_name": "zeiterfassung:index",
        "geplant": [],
    }

    def ready(self):
        from . import ereignisse  # noqa: F401  Korrekturen aus BDE → Korrekturprotokoll
