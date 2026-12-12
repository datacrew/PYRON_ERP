"""Rechte-Modul „Gefahrgut" (P5 Feature E4) – Gefahrgutdaten (ADR), Sicherheitsdatenblätter, Beförderungspapiere.

* lesen     = Übersicht, UN-Nummern, Gefahrgutdaten der Artikel, Sicherheitsdatenblätter, Lieferschein-Prüfung
              mit 1000-Punkte-Berechnung, Beförderungspapiere ansehen/herunterladen, Protokoll
* anlegen   = Beförderungspapier zu einem Lieferschein erzeugen (PDF, archiviert mit SHA-256)
* aendern   = „Gefahrgutdaten pflegen": UN-Nummern-Stamm (inkl. CSV-Import), Gefahrgutdaten am Artikel,
              Sicherheitsdatenblätter hochladen, Gefahrgut-Freigaben der Versanddienstleister, SDB-Prüfung starten
* freigeben = Versand trotz Warnung (veraltetes SDB) – derzeit nur informativ, für spätere Freigabeschritte
* loeschen  = Beförderungspapier stornieren, Gefahrgutdaten eines Artikels entfernen, UN-Eintrag deaktivieren

Standardprofile: Gefahrgutbeauftragter (alle), Lagerist (lesen, anlegen), Vertrieb (lesen), Leitung (lesen,
freigeben); „Nur Lesen" liest. Pflegen (aendern) ist bewusst getrennt vom Lesen.
"""
from django.apps import AppConfig


class GefahrgutConfig(AppConfig):
    name = "apps.gefahrgut"
    label = "gefahrgut"
    verbose_name = "Gefahrgut"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "gefahrgut",
        "name": "Gefahrgut",
        "beschreibung": "Gefahrgutdaten nach ADR am Artikel (UN-Nummer, Klasse, VG, Tunnelcode, LQ/EQ), "
                        "Sicherheitsdatenblätter im DMS mit Versionsstand, 1000-Punkte-Berechnung, "
                        "Beförderungspapier als archiviertes PDF, Gefahrgutetiketten, Versandsperre",
        "icon": "bi-exclamation-diamond",
        "reihenfolge": 56,
        "url_name": "gefahrgut:index",
        "geplant": [],
    }

    def ready(self):
        from django.conf import settings

        if "apps.druck" in settings.INSTALLED_APPS:
            from . import druckquellen

            druckquellen.registrieren()
