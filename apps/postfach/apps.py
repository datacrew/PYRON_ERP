from django.apps import AppConfig


class PostfachConfig(AppConfig):
    """E-Mail-Anbindung: Postfächer (SMTP/IMAP oder Microsoft 365/Graph), Belegversand mit Vorlagen und
    Versandprotokoll, Belegempfang ins DMS.

Rechte (Modul „postfach"):
* lesen = Versandprotokoll und Postfächer ansehen
* anlegen = Belege per E-Mail versenden und Fehlversuche wiederholen (zusätzlich Leserecht im Quellmodul,
  z. B. vertrieb für Rechnungen, einkauf für Bestellungen, fibu_mahnwesen für Mahnungen)
* aendern = E-Mail-Vorlagen pflegen
* freigeben = Postfächer einrichten, Zugangsdaten hinterlegen, Verbindung testen, Abruf starten
* loeschen = Postfächer und Vorlagen löschen
"""

    name = "apps.postfach"
    label = "postfach"
    verbose_name = "E-Mail & Postfächer"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "postfach",
        "name": "E-Mail & Postfächer",
        "beschreibung": "Belegversand per E-Mail (SMTP oder Microsoft 365) mit Vorlagen und Versandprotokoll, "
                        "Postfachabruf ins DMS",
        "icon": "bi-envelope-at",
        "reihenfolge": 88,
        "url_name": "postfach:index",
        "geplant": [],
    }
