"""Rechte-Modul „Personalunterlagen" (P6 Feature C1). Die Oberfläche liegt in apps.personal; dieses Modul existiert
nur für die getrennte Rechtevergabe der Personalunterlagen (digitale Personalakte).

* lesen     = Unterlagen und ihre Fristen sehen und herunterladen (jeder Abruf wird protokolliert)
* anlegen   = Unterlagen hochladen
* aendern   = Frist, Erledigt-Vermerk, Aufbewahrungsfrist, Bemerkung und Sichtbarkeit im Mitarbeiterbereich ändern
* loeschen  = Unterlagen nach Ablauf der Aufbewahrungsfrist löschen (Datenbank-Trigger erzwingt die Frist)
"""
from django.apps import AppConfig


class PersonalUnterlagenConfig(AppConfig):
    name = "apps.personal_unterlagen"
    label = "personal_unterlagen"
    verbose_name = "Personalunterlagen"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "personal_unterlagen",
        "name": "Personalunterlagen",
        "beschreibung": "Personalunterlagen (Verträge, Bescheinigungen, Nachweise) mit Fristen- und "
                        "Aufbewahrungsverwaltung; Datei unveränderlich mit SHA-256, Abrufe protokolliert",
        "icon": "bi-folder-lock",
        "reihenfolge": 57,
        "url_name": "personal:unterlagen",
        "geplant": [],
    }
