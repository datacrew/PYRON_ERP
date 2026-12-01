"""eBay – Sell Fulfillment API und Sell Inventory API (REST).

Dokumentation: https://developer.ebay.com/api-docs/sell/fulfillment/overview.html
* Anmeldung: OAuth2 „refresh_token“-Grant (Basic-Auth mit App-ID/Cert-ID) → Access-Token (Bearer)
* Bestellungen: GET /sell/fulfillment/v1/order?filter=lastmodifieddate:[…]  (Paginierung über „next“)
* Bestand: POST /sell/inventory/v1/bulk_update_price_quantity (max. 25 SKUs je Aufruf; nur Angebote, die über die
  Inventory API angelegt wurden)
* Versand: POST /sell/fulfillment/v1/order/{orderId}/shipping_fulfillment
Marktplatzgebühren übernimmt der Adapter aus „totalMarketplaceFee“ (nur Dokumentation).
"""
import base64
from datetime import timedelta, timezone as dt_timezone

from django.utils import timezone

from . import registrieren
from .base import KanalAdapter, KanalFehler, ZugangFehler, adresse, bestellung, betrag, position

STANDARD_BASIS = "https://api.ebay.com"
SCOPES = ("https://api.ebay.com/oauth/api_scope/sell.fulfillment "
          "https://api.ebay.com/oauth/api_scope/sell.inventory")
BLOCK = 25


def _wert(geld):
    return betrag((geld or {}).get("value"))


@registrieren
class EbayAdapter(KanalAdapter):
    typ = "EBAY"
    name = "eBay"
    _zugriff = None

    @property
    def basis(self):
        return (self.kanal.basis_url or STANDARD_BASIS).rstrip("/")

    def _access_token(self):
        if self._zugriff:
            return self._zugriff
        refresh, secret = self._token_pflicht(), self.kanal.secret()
        if not secret:
            raise ZugangFehler("eBay: Client-Secret (Cert-ID) ist nicht hinterlegt.")
        basic = base64.b64encode(f"{self.kanal.client_id}:{secret}".encode()).decode()
        daten = self.json("POST", f"{self.basis}/identity/v1/oauth2/token", auth_kopf=False,
                          kopfzeilen={"Authorization": f"Basic {basic}"},
                          data={"grant_type": "refresh_token", "refresh_token": refresh, "scope": SCOPES})
        if not daten.get("access_token"):
            raise ZugangFehler("eBay: Anmeldung lieferte kein Access-Token.")
        self._zugriff = daten["access_token"]
        return self._zugriff

    def kopfzeilen(self):
        kopf = {"Authorization": f"Bearer {self._access_token()}"}
        if self.kanal.marktplatz_id:
            kopf["X-EBAY-C-MARKETPLACE-ID"] = self.kanal.marktplatz_id
        return kopf

    def verbindung_testen(self):
        daten = self.json("GET", f"{self.basis}/sell/fulfillment/v1/order", params={"limit": 1})
        return f"Verbunden mit eBay – {daten.get('total', 0)} Bestellung(en) im Konto abrufbar."

    # ------------------------------------------------------------ Bestellungen
    def bestellungen_abrufen(self, seit):
        seit = (seit or timezone.now() - timedelta(days=7)).astimezone(dt_timezone.utc)
        url = f"{self.basis}/sell/fulfillment/v1/order"
        params = {"filter": f"lastmodifieddate:[{seit.strftime('%Y-%m-%dT%H:%M:%S.000Z')}..]", "limit": 200}
        ergebnis = []
        while url:
            daten = self.json("GET", url, params=params)
            ergebnis += [self.normieren(o) for o in daten.get("orders") or []]
            url, params = daten.get("next"), None
        return ergebnis

    @staticmethod
    def _adresse(a, name="", email="", telefon=""):
        a = a or {}
        return adresse(name=name, strasse=a.get("addressLine1", ""), zusatz=a.get("addressLine2", ""),
                       plz=a.get("postalCode", ""), ort=a.get("city", ""), land=a.get("countryCode") or "DE",
                       email=email, telefon=telefon)

    def normieren(self, o):
        kaeufer = o.get("buyer") or {}
        reg = kaeufer.get("buyerRegistrationAddress") or {}
        email = reg.get("email", "")
        ship_to = ((o.get("fulfillmentStartInstructions") or [{}])[0].get("shippingStep") or {}).get("shipTo") or {}
        lieferung = self._adresse(ship_to.get("contactAddress"), ship_to.get("fullName", ""),
                                  ship_to.get("email") or email, (ship_to.get("primaryPhone") or {}).get("phoneNumber", ""))
        kunde = (self._adresse(reg.get("contactAddress"), reg.get("fullName") or kaeufer.get("username", ""), email,
                               (reg.get("primaryPhone") or {}).get("phoneNumber", ""))
                 if reg.get("contactAddress") else dict(lieferung, email=email or lieferung["email"]))
        positionen = []
        for li in o.get("lineItems") or []:
            menge = betrag(li.get("quantity"))
            gesamt = _wert(li.get("lineItemCost"))
            rabatt = sum((_wert(p.get("discountAmount")) for p in li.get("appliedPromotions") or []), betrag(0))
            positionen.append(position(li.get("sku") or "", menge, (gesamt / menge) if menge else gesamt,
                                       bezeichnung=li.get("title", ""), rabatt=rabatt,
                                       externe_id=li.get("lineItemId", ""), listing_id=li.get("legacyItemId", "")))
        preise = o.get("pricingSummary") or {}
        versand = _wert(preise.get("deliveryCost")) - _wert(preise.get("deliveryDiscount"))
        storno = (o.get("cancelStatus") or {}).get("cancelState") == "CANCELED"
        zahlung = o.get("orderPaymentStatus", "")
        ueberspringen = "Zahlung ausstehend" if zahlung in ("PENDING", "FAILED") else ""
        gebuehr = o.get("totalMarketplaceFee")
        return bestellung(
            o["orderId"], nummer=o.get("salesRecordReference") or o["orderId"], datum=o.get("creationDate", ""),
            waehrung=(preise.get("total") or {}).get("currency") or "EUR", kunde=kunde, lieferadresse=lieferung,
            positionen=positionen, versandkosten=versand, gebuehren=_wert(gebuehr) if gebuehr else None,
            preise_brutto=self.kanal.preise_brutto, storniert=storno, ueberspringen=ueberspringen,
            bemerkung=o.get("buyerCheckoutNotes", ""), summe=(preise.get("total") or {}).get("value"))

    # ------------------------------------------------------------ Bestand
    def bestand_melden(self, eintraege):
        ergebnis = {}
        for i in range(0, len(eintraege), BLOCK):
            block = eintraege[i:i + BLOCK]
            daten = self.json("POST", f"{self.basis}/sell/inventory/v1/bulk_update_price_quantity", json={
                "requests": [{"sku": ka.sku, "shipToLocationAvailability": {"quantity": int(menge)}}
                             for ka, menge in block]})
            antworten = {r.get("sku"): r for r in daten.get("responses") or []}
            for ka, _ in block:
                r = antworten.get(ka.sku)
                if r is None:
                    ergebnis[ka.sku] = "eBay hat zu dieser SKU keine Rückmeldung geliefert."
                elif int(r.get("statusCode") or 0) == 200:
                    ergebnis[ka.sku] = None
                else:
                    texte = "; ".join(e.get("message", "") for e in r.get("errors") or []) or f"Status {r.get('statusCode')}"
                    ergebnis[ka.sku] = f"eBay hat die Bestandsmeldung abgelehnt: {texte}"
        return ergebnis

    # ------------------------------------------------------------ Versand
    def versand_melden(self, kanal_bestellung, trackingnummer, dienstleister):
        positionen = [{"lineItemId": p["externe_id"], "quantity": int(betrag(p["menge"]))}
                      for p in (kanal_bestellung.daten or {}).get("positionen", []) if p.get("externe_id")]
        if not positionen:
            raise KanalFehler("eBay: Die Bestellpositionen (lineItemId) fehlen in den gespeicherten Daten.")
        daten = {"lineItems": positionen, "shippedDate": timezone.now().astimezone(dt_timezone.utc)
                 .strftime("%Y-%m-%dT%H:%M:%S.000Z")}
        if trackingnummer:
            daten.update({"shippingCarrierCode": dienstleister or "Other", "trackingNumber": trackingnummer})
        self.anfrage("POST", f"{self.basis}/sell/fulfillment/v1/order/{kanal_bestellung.externe_id}"
                             f"/shipping_fulfillment", json=daten)
