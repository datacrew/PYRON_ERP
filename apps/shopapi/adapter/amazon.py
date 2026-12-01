"""Amazon – Selling Partner API (SP-API).

Dokumentation: https://developer-docs.amazon.com/sp-api/
* Anmeldung: Login with Amazon (LWA) – Refresh-Token + Client-ID/-Secret → Access-Token (Kopfzeile
  x-amz-access-token). Eine AWS-Signatur (SigV4) ist seit Oktober 2023 nicht mehr erforderlich.
* Bestellungen: GET /orders/v0/orders?MarketplaceIds=…&LastUpdatedAfter=… und /orders/v0/orders/{id}/orderItems
* Bestand: PATCH /listings/2021-08-01/items/{sellerId}/{sku} (Attribut fulfillment_availability)
* Versand: POST /orders/v0/orders/{id}/shipmentConfirmation
Bestellungen mit Versand durch Amazon (FBA, FulfillmentChannel „AFN“) werden nicht importiert.
Käuferadresse und E-Mail liefert Amazon nur mit freigegebener PII-Rolle; sonst bleibt der Kunde unvollständig.
"""
from datetime import timedelta, timezone as dt_timezone
from urllib.parse import quote

from django.utils import timezone

from . import registrieren
from .base import KanalAdapter, KanalFehler, ZugangFehler, adresse, bestellung, betrag, position

LWA_URL = "https://api.amazon.com/auth/o2/token"
STANDARD_BASIS = "https://sellingpartnerapi-eu.amazon.com"
NICHT_IMPORTIEREN = {"Pending": "Zahlung noch nicht bestätigt", "PendingAvailability": "Vorbestellung – noch offen",
                     "InvoiceUnconfirmed": "Rechnung unbestätigt"}
CARRIER = {"DHL", "DPD", "UPS", "GLS", "Hermes", "Deutsche Post", "FedEx", "TNT", "USPS", "Royal Mail"}


def _wert(geld):
    return betrag((geld or {}).get("Amount"))


@registrieren
class AmazonAdapter(KanalAdapter):
    typ = "AMAZON"
    name = "Amazon"
    _zugriff = None

    @property
    def basis(self):
        return (self.kanal.basis_url or STANDARD_BASIS).rstrip("/")

    def _access_token(self):
        if self._zugriff:
            return self._zugriff
        refresh, secret = self._token_pflicht(), self.kanal.secret()
        if not secret or not self.kanal.client_id:
            raise ZugangFehler("Amazon: Client-ID und Client-Secret (LWA) müssen hinterlegt sein.")
        daten = self.json("POST", LWA_URL, auth_kopf=False, data={
            "grant_type": "refresh_token", "refresh_token": refresh, "client_id": self.kanal.client_id,
            "client_secret": secret})
        if not daten.get("access_token"):
            raise ZugangFehler("Amazon: Anmeldung (LWA) lieferte kein Access-Token.")
        self._zugriff = daten["access_token"]
        return self._zugriff

    def kopfzeilen(self):
        return {"x-amz-access-token": self._access_token()}

    def verbindung_testen(self):
        daten = self.json("GET", f"{self.basis}/sellers/v1/marketplaceParticipations").get("payload") or []
        maerkte = [p.get("marketplace", {}).get("name") or p.get("marketplace", {}).get("id") for p in daten]
        return f"Verbunden mit Amazon – Marktplätze: {', '.join(m for m in maerkte if m) or 'keine'}."

    # ------------------------------------------------------------ Bestellungen
    def bestellungen_abrufen(self, seit):
        # LastUpdatedAfter muss mindestens 2 Minuten vor „jetzt“ liegen
        seit = min(seit or timezone.now() - timedelta(days=7), timezone.now() - timedelta(minutes=3))
        params = {"MarketplaceIds": self.kanal.marktplatz_id,
                  "LastUpdatedAfter": seit.astimezone(dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        ergebnis = []
        while True:
            payload = self.json("GET", f"{self.basis}/orders/v0/orders", params=params).get("payload") or {}
            for o in payload.get("Orders") or []:
                ergebnis.append(self.normieren(o, self._positionen(o["AmazonOrderId"])))
            if not payload.get("NextToken"):
                return ergebnis
            params = {"MarketplaceIds": self.kanal.marktplatz_id, "NextToken": payload["NextToken"]}

    def _positionen(self, bestell_id):
        positionen, params = [], {}
        while True:
            payload = self.json("GET", f"{self.basis}/orders/v0/orders/{bestell_id}/orderItems",
                                params=params).get("payload") or {}
            positionen += payload.get("OrderItems") or []
            if not payload.get("NextToken"):
                return positionen
            params = {"NextToken": payload["NextToken"]}

    def normieren(self, o, items):
        kaeufer = o.get("BuyerInfo") or {}
        a = o.get("ShippingAddress") or {}
        lieferung = adresse(name=a.get("Name") or kaeufer.get("BuyerName", ""), strasse=a.get("AddressLine1", ""),
                            zusatz=" ".join(x for x in (a.get("AddressLine2"), a.get("AddressLine3")) if x),
                            plz=a.get("PostalCode", ""), ort=a.get("City", ""), land=a.get("CountryCode") or "DE",
                            email=kaeufer.get("BuyerEmail", ""), telefon=a.get("Phone", ""))
        positionen, versand = [], betrag(0)
        for it in items:
            menge = betrag(it.get("QuantityOrdered"))
            gesamt = _wert(it.get("ItemPrice"))
            positionen.append(position(
                it.get("SellerSKU", ""), menge, (gesamt / menge) if menge else gesamt, bezeichnung=it.get("Title", ""),
                rabatt=_wert(it.get("PromotionDiscount")), externe_id=it.get("OrderItemId", ""),
                listing_id=it.get("ASIN", "")))
            versand += _wert(it.get("ShippingPrice")) - _wert(it.get("ShippingDiscount"))
        status = o.get("OrderStatus", "")
        ueberspringen = NICHT_IMPORTIEREN.get(status, "")
        if o.get("FulfillmentChannel") == "AFN":
            ueberspringen = "Versand durch Amazon (FBA) – wird nicht importiert"
        return bestellung(
            o["AmazonOrderId"], nummer=o["AmazonOrderId"], datum=o.get("PurchaseDate", ""),
            waehrung=(o.get("OrderTotal") or {}).get("CurrencyCode") or "EUR", kunde=lieferung,
            lieferadresse=lieferung, positionen=positionen, versandkosten=versand, preise_brutto=self.kanal.preise_brutto,
            storniert=status == "Canceled", ueberspringen=ueberspringen,
            summe=(o.get("OrderTotal") or {}).get("Amount"))

    # ------------------------------------------------------------ Bestand
    def bestand_melden(self, eintraege):
        ergebnis = {}
        for ka, menge in eintraege:
            url = f"{self.basis}/listings/2021-08-01/items/{quote(self.kanal.konto_kennung)}/{quote(ka.sku, safe='')}"
            daten = {"productType": "PRODUCT", "patches": [{
                "op": "replace", "path": "/attributes/fulfillment_availability",
                "value": [{"fulfillment_channel_code": "DEFAULT", "quantity": int(menge)}]}]}
            try:
                antwort = self.json("PATCH", url, params={"marketplaceIds": self.kanal.marktplatz_id}, json=daten)
            except ZugangFehler:
                raise
            except KanalFehler as exc:
                if exc.wiederholbar:
                    raise
                ergebnis[ka.sku] = str(exc)
                continue
            if antwort.get("status") == "ACCEPTED":
                ergebnis[ka.sku] = None
            else:
                probleme = "; ".join(i.get("message", "") for i in antwort.get("issues") or [] if
                                     i.get("severity") == "ERROR") or antwort.get("status", "unbekannt")
                ergebnis[ka.sku] = f"Amazon hat die Bestandsmeldung abgelehnt: {probleme}"
        return ergebnis

    # ------------------------------------------------------------ Versand
    def versand_melden(self, kanal_bestellung, trackingnummer, dienstleister):
        positionen = [{"orderItemId": p["externe_id"], "quantity": int(betrag(p["menge"]))}
                      for p in (kanal_bestellung.daten or {}).get("positionen", []) if p.get("externe_id")]
        if not positionen:
            raise KanalFehler("Amazon: Die Bestellpositionen (OrderItemId) fehlen in den gespeicherten Daten.")
        paket = {"packageReferenceId": str(kanal_bestellung.versandmeldungen.count() or 1),
                 "shipDate": timezone.now().strftime("%Y-%m-%dT%H:%M:%SZ"), "orderItems": positionen,
                 "trackingNumber": trackingnummer or ""}
        if dienstleister in CARRIER:
            paket["carrierCode"] = dienstleister
        else:
            paket.update({"carrierCode": "Other", "carrierName": dienstleister or "Sonstige"})
        self.anfrage("POST", f"{self.basis}/orders/v0/orders/{kanal_bestellung.externe_id}/shipmentConfirmation",
                     json={"marketplaceId": self.kanal.marktplatz_id, "packageDetail": paket})
