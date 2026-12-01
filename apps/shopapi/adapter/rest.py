"""Generische REST-Schnittstelle für eigene Shops/Middleware (Format von PYRON vorgegeben, siehe Hilfe).

Authentifizierung: ``Authorization: Bearer <Zugangstoken>``.
* GET  {basis}/ping                       → beliebige 2xx-Antwort (Verbindungstest)
* GET  {basis}/orders?since=<ISO-8601>    → {"orders": [<Bestellung im PYRON-Format>], "next": "<URL>"|null}
* POST {basis}/inventory                  ← {"items": [{"sku": "...", "quantity": 5}]}
                                          → {"errors": {"<sku>": "<Text>"}} (optional)
* POST {basis}/orders/{id}/shipment       ← {"carrier": "DHL", "tracking_number": "..."}

Bestellung im PYRON-Format::

    {"id": "1001", "number": "#1001", "created_at": "2026-12-01T10:00:00Z", "currency": "EUR",
     "prices_include_tax": true, "cancelled": false,
     "customer": {"name": "...", "email": "...", "phone": "...", "street": "...", "zip": "...", "city": "...",
                  "country": "DE"},
     "shipping_address": {... wie customer ...} | null,
     "items": [{"id": "1", "sku": "A-1", "title": "...", "quantity": 2, "price": "11.90", "tax_rate": "19",
                "discount": "0.00"}],
     "shipping": "4.90", "shipping_tax_rate": "19", "fees": "1.20", "note": ""}
"""
from . import registrieren
from .base import KanalAdapter, KanalFehler, adresse, bestellung, position


def _adr(d):
    if not d:
        return None
    return adresse(name=d.get("name", ""), strasse=d.get("street", ""), zusatz=d.get("street2", ""),
                   plz=str(d.get("zip", "")), ort=d.get("city", ""), land=d.get("country") or "DE",
                   email=d.get("email", ""), telefon=d.get("phone", ""))


@registrieren
class RestAdapter(KanalAdapter):
    typ = "REST"
    name = "REST-Schnittstelle"

    @property
    def basis(self):
        return (self.kanal.basis_url or "").rstrip("/")

    def kopfzeilen(self):
        return {"Authorization": f"Bearer {self._token_pflicht()}"}

    def verbindung_testen(self):
        self.anfrage("GET", f"{self.basis}/ping")
        return f"Verbunden mit {self.basis}."

    def bestellungen_abrufen(self, seit):
        url, params, ergebnis = f"{self.basis}/orders", ({"since": seit.isoformat()} if seit else {}), []
        while url:
            daten = self.json("GET", url, params=params)
            ergebnis += [self.normieren(o) for o in daten.get("orders") or []]
            url, params = daten.get("next"), None
        return ergebnis

    def normieren(self, o):
        if not o.get("id"):
            raise KanalFehler("REST-Schnittstelle: Bestellung ohne „id“ erhalten.")
        positionen = [position(i.get("sku", ""), i.get("quantity"), i.get("price"), bezeichnung=i.get("title", ""),
                               steuersatz=i.get("tax_rate"), rabatt=i.get("discount") or 0, externe_id=i.get("id", ""))
                      for i in o.get("items") or []]
        return bestellung(o["id"], nummer=o.get("number") or o["id"], datum=o.get("created_at", ""),
                          waehrung=o.get("currency") or "EUR", kunde=_adr(o.get("customer")) or adresse(),
                          lieferadresse=_adr(o.get("shipping_address")), positionen=positionen,
                          versandkosten=o.get("shipping") or 0, versand_steuersatz=o.get("shipping_tax_rate"),
                          gebuehren=o.get("fees"), preise_brutto=o.get("prices_include_tax", self.kanal.preise_brutto),
                          storniert=bool(o.get("cancelled")), bemerkung=o.get("note", ""), summe=o.get("total"))

    def bestand_melden(self, eintraege):
        daten = self.json("POST", f"{self.basis}/inventory",
                          json={"items": [{"sku": ka.sku, "quantity": int(menge)} for ka, menge in eintraege]})
        fehler = daten.get("errors") or {}
        return {ka.sku: (str(fehler[ka.sku]) if ka.sku in fehler else None) for ka, _ in eintraege}

    def versand_melden(self, kanal_bestellung, trackingnummer, dienstleister):
        self.anfrage("POST", f"{self.basis}/orders/{kanal_bestellung.externe_id}/shipment",
                     json={"carrier": dienstleister or "", "tracking_number": trackingnummer or ""})
