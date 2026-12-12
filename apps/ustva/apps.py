"""Rechte-Modul „Umsatzsteuer-Meldungen“ (P5 Feature E2) – UStVA, Zusammenfassende Meldung und OSS-Meldung.

* lesen     = Übersicht mit Fristen, Meldungen, Kennzahlen/Zeilen, Protokoll, Exportdateien herunterladen
* anlegen   = Meldung bzw. Korrekturmeldung erzeugen und neu berechnen (nur Entwurf)
* aendern   = Einstellungen und Steuerschlüssel-Zuordnungen (ZM-Art, OSS-Land) pflegen
* freigeben = Freigabe durch den Steuerberater dokumentieren/zurücknehmen und Meldung abgeben (festschreiben)
* loeschen  = Entwurf verwerfen (abgegebene Meldungen sind unlöschbar)

Standardprofile: nur Buchhaltung (alle Rechte) und Leitung (lesen, freigeben); im Profil „Nur Lesen“ nicht enthalten.
"""
from django.apps import AppConfig


class UStVAConfig(AppConfig):
    name = "apps.ustva"
    label = "ustva"
    verbose_name = "Umsatzsteuer-Meldungen"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "ustva",
        "name": "Umsatzsteuer-Meldungen",
        "beschreibung": "Umsatzsteuer-Voranmeldung, Zusammenfassende Meldung und OSS-Meldung aus der Fibu: "
                        "Kennzahlen je Steuerschlüssel, Rundung, Korrekturmeldungen, Export als ELSTER-XML/CSV, "
                        "dokumentierte Freigabe durch den Steuerberater, GoBD-Festschreibung mit Prüfsumme",
        "icon": "bi-percent",
        "reihenfolge": 26,
        "url_name": "ustva:index",
        "geplant": [],
    }
