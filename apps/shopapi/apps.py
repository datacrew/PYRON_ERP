"""Rechte-Modul „Shop-API“ und Marktplatz-Anbindung (Feature 1).

* Shop-REST-API (Oberfläche in apps.vertrieb): lesen = Shops/Bestellungen ansehen, anlegen/aendern = Shops anlegen
  und API-Token erzeugen. Die Shops selbst authentifizieren sich mit ihrem Token (nicht über Benutzerrechte).
* Verkaufskanäle (Shopify, Amazon, eBay, generisch REST; dieses Paket): lesen = Kanäle, Protokolle, Klärfälle
  ansehen; anlegen = Kanal/Zuordnung anlegen; aendern = bearbeiten, synchronisieren, Klärfälle erledigen,
  Trackingnummern erfassen; loeschen = Kanal/Zuordnung löschen."""
from django.apps import AppConfig


class ShopapiConfig(AppConfig):
    name = "apps.shopapi"
    label = "shopapi"
    verbose_name = "Shop-API"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "shopapi",
        "name": "Shops & Marktplätze",
        "beschreibung": "Onlineshops (Shop-API), Marktplätze Shopify/Amazon/eBay, Bestell- und Bestandsabgleich",
        "icon": "bi-cart",
        "reihenfolge": 64,
        "url_name": "vertrieb:shops",
        "geplant": [],
    }

    def ready(self):
        from . import ereignisse  # noqa: F401  Versandmeldung bei gebuchtem Lieferschein
