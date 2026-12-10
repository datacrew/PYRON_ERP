"""Rechte-Modul „Drucken & Druckerverwaltung“ (P5 Feature A1).

* lesen     = Drucker, Druckregeln, Druckaufträge und Druckprotokoll ansehen, Druckdatei herunterladen
* anlegen   = drucken (Druckauftrag anlegen), eigene Aufträge wiederholen/abbrechen
* aendern   = Drucker und Druckregeln pflegen, Status prüfen, Testseite, CUPS-Import,
              Aufträge anderer Benutzer wiederholen/abbrechen
* freigeben = (derzeit ohne Funktion)
* loeschen  = Drucker ohne Aufträge und Druckregeln löschen

Gedruckt wird über einen CUPS-Server (pycups oder lp/lpstat). Ohne CUPS bleibt es beim PDF-Download.
"""
from django.apps import AppConfig


class DruckConfig(AppConfig):
    name = "apps.druck"
    label = "druck"
    verbose_name = "Drucken"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "druck",
        "name": "Drucken & Druckerverwaltung",
        "beschreibung": "Drucker im CUPS-Server, Standarddrucker je Belegart und Benutzer, Druckaufträge mit Status, "
                        "Wiederholen/Abbrechen und lückenlosem Druckprotokoll; Raw-Druck (ZPL) für Etikettendrucker",
        "icon": "bi-printer",
        "reihenfolge": 92,
        "url_name": "druck:index",
        "geplant": [],
    }
