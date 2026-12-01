"""Tests Marktplatz-Anbindung (Feature 1): Adapter mit gemockten HTTP-Antworten (Shopify, Amazon, eBay, REST),
Bestellimport (Idempotenz, Brutto/Netto, Rabatt, Versand, Gebühren, Klärfälle), Bestandsabgleich, Versandmeldung,
Fehler/Backoff über die Job-Queue, Shopify-Webhook-Signatur, Rechte, REST-API und Oberfläche.

Es gibt keine Netzwerkaufrufe: jede HTTP-Anfrage läuft über ``FakeSession``."""
import base64
import hashlib
import hmac
import json
import os
from datetime import timedelta
from decimal import Decimal
from unittest import mock

import requests
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.models import AuditLog
from apps.jobs import queue
from apps.jobs.models import Job, Zeitplan
from apps.lager import services as lager
from apps.lager.models import Bestandsart, Lagerort
from apps.stammdaten.models import Artikel, Einheit, Geschaeftspartner, Steuersatz
from apps.vertrieb import services as VS
from apps.vertrieb.models import Auftrag

from . import abgleich, bestellimport, sync
from .adapter import adapter_fuer
from .adapter.base import KanalFehler, RateLimitFehler, VerbindungsFehler, ZugangFehler
from .models import Klaerfall, KanalArtikel, KanalBestellung, SyncLauf, Verkaufskanal, Versandmeldung

D = Decimal


# ------------------------------------------------------------------ HTTP-Attrappe

class Antwort:
    def __init__(self, status=200, daten=None, headers=None, links=None):
        self.status_code = status
        self._daten = daten
        self.headers = headers or {}
        self.links = links or {}
        self.content = b"" if daten is None else json.dumps(daten).encode()
        self.text = self.content.decode()

    def json(self):
        if self._daten is None:
            raise ValueError("kein JSON")
        return self._daten


class FakeSession:
    """Liefert vorbereitete Antworten der Reihe nach je (Methode, URL-Bestandteil); protokolliert alle Aufrufe."""

    def __init__(self, *antworten):
        self.antworten = list(antworten)
        self.aufrufe = []

    def request(self, methode, url, headers=None, **kwargs):
        self.aufrufe.append({"methode": methode, "url": url, "headers": headers or {}, **kwargs})
        for i, (m, teil, antwort) in enumerate(self.antworten):
            if m == methode and teil in url:
                del self.antworten[i]
                if isinstance(antwort, Exception):
                    raise antwort
                return antwort
        raise AssertionError(f"Unerwartete Anfrage {methode} {url}")

    def aufruf(self, methode, teil):
        return next(a for a in self.aufrufe if a["methode"] == methode and teil in a["url"])


def adapter(kanal, *antworten):
    return adapter_fuer(kanal, session=FakeSession(*antworten), schlafen=lambda s: None)


def shopify_order(oid=1001, sku="F-5000", menge=2, preis="119.00", rabatt=None, versand="5.95",
                  email="kaeufer@example.com", **extra):
    o = {"id": oid, "name": f"#{oid}", "created_at": "2026-11-30T10:00:00+01:00", "currency": "EUR",
         "email": email, "taxes_included": True, "financial_status": "paid", "cancelled_at": None,
         "total_price": "243.95", "note": "Bitte klingeln",
         "customer": {"first_name": "Erika", "last_name": "Muster"},
         "billing_address": {"first_name": "Erika", "last_name": "Muster", "address1": "Hauptstr. 1",
                             "zip": "70173", "city": "Stuttgart", "country_code": "DE"},
         "shipping_address": {"first_name": "Erika", "last_name": "Muster", "address1": "Hauptstr. 1",
                              "zip": "70173", "city": "Stuttgart", "country_code": "DE"},
         "line_items": [{"id": 11, "variant_id": 77, "sku": sku, "quantity": menge, "price": preis,
                         "name": "Shop-Artikel", "tax_lines": [{"rate": 0.19}],
                         "discount_allocations": [{"amount": rabatt}] if rabatt else []}],
         "shipping_lines": [{"price": versand, "tax_lines": [{"rate": 0.19}]}] if versand else []}
    o.update(extra)
    return o


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        User = get_user_model()
        cls.admin = User.objects.get(username="admin")
        cls.vt = User.objects.get(username="vertrieb")
        cls.lg = User.objects.get(username="lager")
        cls.gast = User.objects.get(username="gast")
        cls.f5000 = Artikel.objects.get(artikelnummer="F-5000")
        cls.f5010 = Artikel.objects.get(artikelnummer="F-5010")
        cls.fl = Lagerort.objects.get(code="FL")
        cls.versandartikel = Artikel.objects.create(
            artikelnummer="VERSAND-MP", bezeichnung="Versandkosten", art="HANDELSWARE",
            einheit=Einheit.objects.get(code="Stk"), steuersatz=Steuersatz.objects.get(code="UST19"),
            verkaufspreis=D("0"))
        cls.shopify = Verkaufskanal.objects.create(
            name="Testshop", typ=Verkaufskanal.Typ.SHOPIFY, basis_url="https://test.myshopify.com",
            zugangstoken="shpat_geheim123", webhook_geheimnis="whsec_test", standort_id="555",
            versandartikel=cls.versandartikel)
        cls.rest = Verkaufskanal.objects.create(
            name="Eigener Shop", typ=Verkaufskanal.Typ.REST, basis_url="https://shop.example.com/api",
            zugangstoken="rest-token", versandartikel=cls.versandartikel)

    def setUp(self):
        cache.clear()

    def importieren(self, kanal, daten):
        return bestellimport.bestellung_verarbeiten(kanal, daten)

    def zugang(self, artikel, menge=100):
        lager.buchen(lager.Art.ZUGANG, artikel, menge, nach=(self.fl, None, Bestandsart.FREI), preis=D("5"))


# ------------------------------------------------------------------ Adapter

class AdapterTests(Basis):
    def test_shopify_bestellungen_mit_folgeseite_und_normierung(self):
        ad = adapter(self.shopify,
                     ("GET", "/orders.json", Antwort(200, {"orders": [shopify_order(1001)]},
                                                     links={"next": {"url": "https://test.myshopify.com/seite2"}})),
                     ("GET", "/seite2", Antwort(200, {"orders": [shopify_order(1002, rabatt="23.80")]})))
        bestellungen = ad.bestellungen_abrufen(timezone.now() - timedelta(days=1))
        self.assertEqual([b["externe_id"] for b in bestellungen], ["1001", "1002"])
        b = bestellungen[1]
        self.assertEqual((b["nummer"], b["waehrung"], b["preise_brutto"]), ("#1002", "EUR", True))
        self.assertEqual(b["positionen"][0]["steuersatz"], "19.00")
        self.assertEqual(b["positionen"][0]["rabatt"], "23.80")
        self.assertEqual(b["versandkosten"], "5.95")
        self.assertEqual(b["kunde"]["name"], "Erika Muster")
        erster = ad.session.aufrufe[0]
        self.assertEqual(erster["headers"]["X-Shopify-Access-Token"], "shpat_geheim123")
        self.assertIn("/admin/api/2024-10/orders.json", erster["url"])
        self.assertIn("updated_at_min", erster["params"])
        self.assertIsNone(ad.session.aufrufe[1]["params"])  # Folge-URL enthält page_info bereits

    def test_shopify_pending_und_storno_werden_markiert(self):
        ad = adapter(self.shopify)
        self.assertEqual(ad.normieren(shopify_order(financial_status="pending"))["ueberspringen"],
                         "Zahlung ausstehend")
        self.assertTrue(ad.normieren(shopify_order(cancelled_at="2026-11-30T12:00:00Z"))["storniert"])

    def test_shopify_bestand_ueber_graphql_und_inventory_levels(self):
        ka = KanalArtikel.objects.create(kanal=self.shopify, sku="F-5000", artikel=self.f5000)
        ad = adapter(self.shopify,
                     ("POST", "/graphql.json", Antwort(200, {"data": {"productVariants": {"edges": [
                         {"node": {"sku": "F-5000", "inventoryItem": {"id": "gid://shopify/InventoryItem/987"}}}]}}})),
                     ("POST", "/inventory_levels/set.json", Antwort(200, {"inventory_level": {}})))
        self.assertEqual(ad.bestand_melden([(ka, D(7))]), {"F-5000": None})
        self.assertEqual(ka.listing_id, "987")
        self.assertEqual(ad.session.aufruf("POST", "inventory_levels")["json"],
                         {"location_id": 555, "inventory_item_id": 987, "available": 7})
        # unbekannte SKU → Fehlertext je SKU, kein Abbruch
        ka2 = KanalArtikel.objects.create(kanal=self.shopify, sku="GIBTSNICHT", artikel=self.f5010)
        ad = adapter(self.shopify, ("POST", "/graphql.json", Antwort(200, {"data": {"productVariants": {"edges": []}}})))
        self.assertIn("nicht vorhanden", ad.bestand_melden([(ka2, D(1))])["GIBTSNICHT"])
        # ohne Location-ID
        self.shopify.standort_id = ""
        with self.assertRaises(KanalFehler):
            adapter(self.shopify).bestand_melden([(ka, D(1))])

    def test_shopify_versand_mit_tracking(self):
        kb = KanalBestellung.objects.create(kanal=self.shopify, externe_id="1001", externe_nummer="#1001")
        ad = adapter(self.shopify,
                     ("GET", "/orders/1001/fulfillment_orders.json", Antwort(200, {"fulfillment_orders": [
                         {"id": 5, "status": "open"}, {"id": 6, "status": "closed"}]})),
                     ("POST", "/fulfillments.json", Antwort(201, {"fulfillment": {"id": 1}})))
        ad.versand_melden(kb, "00340434", "DHL")
        f = ad.session.aufruf("POST", "/fulfillments.json")["json"]["fulfillment"]
        self.assertEqual(f["line_items_by_fulfillment_order"], [{"fulfillment_order_id": 5}])
        self.assertEqual(f["tracking_info"], {"number": "00340434", "company": "DHL"})
        ad = adapter(self.shopify, ("GET", "fulfillment_orders", Antwort(200, {"fulfillment_orders": []})))
        with self.assertRaises(KanalFehler):
            ad.versand_melden(kb, "1", "DHL")

    def _amazon(self):
        return Verkaufskanal.objects.create(
            name="Amazon DE", typ=Verkaufskanal.Typ.AMAZON, konto_kennung="A2SELLER", client_id="amzn1.app",
            client_secret="lwa-secret", zugangstoken="Atzr|refresh", marktplatz_id="A1PA6795UKMFR9")

    def test_amazon_lwa_bestellungen_fba_bestand_versand(self):
        kanal = self._amazon()
        mfn = {"AmazonOrderId": "302-1", "OrderStatus": "Unshipped", "FulfillmentChannel": "MFN",
               "PurchaseDate": "2026-11-30T09:00:00Z", "OrderTotal": {"CurrencyCode": "EUR", "Amount": "59.50"},
               "BuyerInfo": {"BuyerEmail": "x@marketplace.amazon.de"},
               "ShippingAddress": {"Name": "Max Käufer", "AddressLine1": "Weg 2", "PostalCode": "80331",
                                   "City": "München", "CountryCode": "DE"}}
        fba = dict(mfn, AmazonOrderId="302-2", FulfillmentChannel="AFN")
        items = {"payload": {"OrderItems": [{"SellerSKU": "F-5000", "OrderItemId": "OI-1", "QuantityOrdered": 1,
                                             "ItemPrice": {"Amount": "59.50"}, "Title": "Artikel",
                                             "ShippingPrice": {"Amount": "0.00"}}]}}
        ad = adapter(kanal,
                     ("POST", "api.amazon.com/auth/o2/token", Antwort(200, {"access_token": "Atza|zugriff"})),
                     ("GET", "/orders/v0/orders", Antwort(200, {"payload": {"Orders": [mfn, fba]}})),
                     ("GET", "/orders/302-1/orderItems", Antwort(200, items)),
                     ("GET", "/orders/302-2/orderItems", Antwort(200, items)))
        b = ad.bestellungen_abrufen(None)
        self.assertEqual(ad.session.aufrufe[0]["data"]["grant_type"], "refresh_token")
        self.assertNotIn("x-amz-access-token", ad.session.aufrufe[0]["headers"])
        self.assertEqual(ad.session.aufrufe[1]["headers"]["x-amz-access-token"], "Atza|zugriff")
        self.assertEqual(ad.session.aufrufe[1]["params"]["MarketplaceIds"], "A1PA6795UKMFR9")
        self.assertEqual(b[0]["ueberspringen"], "")
        self.assertIn("FBA", b[1]["ueberspringen"])
        self.assertEqual(b[0]["positionen"][0]["externe_id"], "OI-1")
        self.assertEqual(b[0]["kunde"]["plz"], "80331")

        ka1 = KanalArtikel.objects.create(kanal=kanal, sku="F-5000", artikel=self.f5000)
        ka2 = KanalArtikel.objects.create(kanal=kanal, sku="F 5010/X", artikel=self.f5010)
        ad = adapter(kanal, ("POST", "/auth/o2/token", Antwort(200, {"access_token": "t"})),
                     ("PATCH", "/items/A2SELLER/F-5000", Antwort(200, {"status": "ACCEPTED"})),
                     ("PATCH", "/items/A2SELLER/F%205010%2FX", Antwort(200, {"status": "INVALID", "issues": [
                         {"severity": "ERROR", "message": "SKU unbekannt"}]})))
        ergebnis = ad.bestand_melden([(ka1, D(4)), (ka2, D(0))])
        self.assertIsNone(ergebnis["F-5000"])
        self.assertIn("SKU unbekannt", ergebnis["F 5010/X"])
        patch = ad.session.aufruf("PATCH", "F-5000")["json"]["patches"][0]
        self.assertEqual(patch["value"][0]["quantity"], 4)

        kb = KanalBestellung.objects.create(kanal=kanal, externe_id="302-1", daten=b[0])
        ad = adapter(kanal, ("POST", "/auth/o2/token", Antwort(200, {"access_token": "t"})),
                     ("POST", "/orders/v0/orders/302-1/shipmentConfirmation", Antwort(204)))
        ad.versand_melden(kb, "JJD000", "DHL")
        paket = ad.session.aufruf("POST", "shipmentConfirmation")["json"]["packageDetail"]
        self.assertEqual((paket["carrierCode"], paket["trackingNumber"]), ("DHL", "JJD000"))
        self.assertEqual(paket["orderItems"], [{"orderItemId": "OI-1", "quantity": 1}])

    def test_amazon_ohne_client_secret_ist_zugangsfehler(self):
        kanal = self._amazon()
        kanal.client_secret = ""
        with self.assertRaises(ZugangFehler):
            adapter(kanal).bestellungen_abrufen(None)

    def test_ebay_token_bestellungen_gebuehren_bestand_versand(self):
        kanal = Verkaufskanal.objects.create(name="eBay", typ=Verkaufskanal.Typ.EBAY, client_id="APP-ID",
                                             client_secret="CERT-ID", zugangstoken="v^1.1#refresh",
                                             marktplatz_id="EBAY_DE")
        order = {"orderId": "12-345", "salesRecordReference": "1001", "creationDate": "2026-11-30T08:00:00.000Z",
                 "orderPaymentStatus": "PAID", "buyer": {"username": "kaeufer1", "buyerRegistrationAddress": {
                     "email": "k@ebay.example", "fullName": "Karl Käufer"}},
                 "pricingSummary": {"total": {"value": "35.70", "currency": "EUR"},
                                    "deliveryCost": {"value": "5.95"}},
                 "totalMarketplaceFee": {"value": "3.21", "currency": "EUR"},
                 "fulfillmentStartInstructions": [{"shippingStep": {"shipTo": {
                     "fullName": "Karl Käufer", "contactAddress": {"addressLine1": "Gasse 3", "postalCode": "10115",
                                                                   "city": "Berlin", "countryCode": "DE"}}}}],
                 "lineItems": [{"lineItemId": "L1", "sku": "F-5010", "quantity": 1, "title": "Teil",
                                "lineItemCost": {"value": "29.75"}, "legacyItemId": "1234"}]}
        ad = adapter(kanal, ("POST", "/identity/v1/oauth2/token", Antwort(200, {"access_token": "v^1.1#zugriff"})),
                     ("GET", "/sell/fulfillment/v1/order", Antwort(200, {"orders": [order], "next": None})))
        b = ad.bestellungen_abrufen(None)[0]
        basic = base64.b64encode(b"APP-ID:CERT-ID").decode()
        self.assertEqual(ad.session.aufrufe[0]["headers"]["Authorization"], f"Basic {basic}")
        self.assertEqual(ad.session.aufrufe[1]["headers"]["Authorization"], "Bearer v^1.1#zugriff")
        self.assertEqual(ad.session.aufrufe[1]["headers"]["X-EBAY-C-MARKETPLACE-ID"], "EBAY_DE")
        self.assertEqual((b["nummer"], b["gebuehren"], b["versandkosten"]), ("1001", "3.21", "5.95"))
        self.assertEqual((b["kunde"]["email"], b["lieferadresse"]["ort"]), ("k@ebay.example", "Berlin"))

        kanal.versandartikel = self.versandartikel
        kb, code, _ = self.importieren(kanal, b)
        self.assertEqual(code, bestellimport.NEU)
        self.assertEqual(kb.gebuehren, D("3.21"))
        self.assertIn("Marktplatzgebühren: 3.21 EUR", kb.auftrag.bemerkung)

        ka = KanalArtikel.objects.get(kanal=kanal, sku="F-5010")
        ka2 = KanalArtikel.objects.create(kanal=kanal, sku="ALT", artikel=self.f5000)
        ad = adapter(kanal, ("POST", "/oauth2/token", Antwort(200, {"access_token": "t"})),
                     ("POST", "bulk_update_price_quantity", Antwort(200, {"responses": [
                         {"sku": "F-5010", "statusCode": 200},
                         {"sku": "ALT", "statusCode": 400, "errors": [{"message": "Angebot beendet"}]}]})))
        ergebnis = ad.bestand_melden([(ka, D(3)), (ka2, D(1))])
        self.assertEqual(ergebnis, {"F-5010": None, "ALT": "eBay hat die Bestandsmeldung abgelehnt: Angebot beendet"})

        ad = adapter(kanal, ("POST", "/oauth2/token", Antwort(200, {"access_token": "t"})),
                     ("POST", "/order/12-345/shipping_fulfillment", Antwort(201)))
        ad.versand_melden(kb, "H1234", "HERMES")
        daten = ad.session.aufruf("POST", "shipping_fulfillment")["json"]
        self.assertEqual(daten["lineItems"], [{"lineItemId": "L1", "quantity": 1}])
        self.assertEqual((daten["trackingNumber"], daten["shippingCarrierCode"]), ("H1234", "HERMES"))

    def test_rest_bestellungen_bestand_versand(self):
        o = {"id": "A-1", "number": "W-1", "currency": "EUR", "prices_include_tax": False,
             "customer": {"name": "Netto GmbH", "email": "info@netto.example", "zip": "50667", "city": "Köln"},
             "items": [{"id": "1", "sku": "F-5000", "quantity": 1, "price": "100.00", "tax_rate": "19"}],
             "shipping": "0", "fees": "1.20"}
        ad = adapter(self.rest, ("GET", "/orders", Antwort(200, {"orders": [o], "next": "https://shop.example.com/api/orders?p=2"})),
                     ("GET", "/orders?p=2", Antwort(200, {"orders": [], "next": None})))
        b = ad.bestellungen_abrufen(None)
        self.assertEqual(len(b), 1)
        self.assertEqual(ad.session.aufrufe[0]["headers"]["Authorization"], "Bearer rest-token")
        self.assertFalse(b[0]["preise_brutto"])
        kb, code, _ = self.importieren(self.rest, b[0])
        self.assertEqual(code, bestellimport.NEU)
        self.assertEqual(kb.auftrag.positionen.get().einzelpreis, D("100.0000"))  # Nettopreis unverändert

        ka = KanalArtikel.objects.get(kanal=self.rest, sku="F-5000")
        ad = adapter(self.rest, ("POST", "/inventory", Antwort(200, {"errors": {}})))
        self.assertEqual(ad.bestand_melden([(ka, D(9))]), {"F-5000": None})
        self.assertEqual(ad.session.aufrufe[0]["json"], {"items": [{"sku": "F-5000", "quantity": 9}]})
        ad = adapter(self.rest, ("POST", "/orders/A-1/shipment", Antwort(204)))
        ad.versand_melden(kb, "T-1", "DPD")
        self.assertEqual(ad.session.aufrufe[0]["json"], {"carrier": "DPD", "tracking_number": "T-1"})

    def test_rest_ohne_token_ist_zugangsfehler(self):
        self.rest.zugangstoken = ""
        with self.assertRaises(ZugangFehler):
            adapter(self.rest).bestellungen_abrufen(None)


class FehlerbehandlungTests(Basis):
    def test_rate_limit_mit_retry_after_und_erfolg(self):
        pausen = []
        ad = adapter_fuer(self.rest, schlafen=pausen.append, session=FakeSession(
            ("GET", "/ping", Antwort(429, {"message": "zu viele"}, headers={"Retry-After": "2"})),
            ("GET", "/ping", Antwort(503, {})),
            ("GET", "/ping", Antwort(200, {}))))
        self.assertIn("Verbunden", ad.verbindung_testen())
        self.assertEqual(pausen, [2.0, 2])  # Retry-After, danach exponentiell (2^1)

    def test_dauerhaftes_rate_limit_wird_wiederholbarer_fehler(self):
        ad = adapter(self.rest, *[("GET", "/ping", Antwort(429, {}, headers={"Retry-After": "999"}))] * 4)
        with self.assertRaises(RateLimitFehler) as cm:
            ad.verbindung_testen()
        self.assertTrue(cm.exception.wiederholbar)
        self.assertIn("Anfragelimit", str(cm.exception))
        self.assertEqual(len(ad.session.aufrufe), 4)

    def test_verbindungsfehler_und_http_fehler_deutsch(self):
        ad = adapter(self.rest, *[("GET", "/ping", requests.ConnectionError("weg"))] * 4)
        with self.assertRaises(VerbindungsFehler):
            ad.verbindung_testen()
        ad = adapter(self.rest, ("GET", "/ping", Antwort(401, {"error": "invalid_token"})))
        with self.assertRaises(ZugangFehler) as cm:
            ad.verbindung_testen()
        self.assertIn("Zugriff verweigert", str(cm.exception))
        self.assertFalse(cm.exception.wiederholbar)
        ad = adapter(self.rest, ("GET", "/ping", Antwort(422, {"message": "Ungültig"})))
        with self.assertRaisesMessage(KanalFehler, "Anfrage abgelehnt (HTTP 422): Ungültig"):
            ad.verbindung_testen()

    def test_job_backoff_bei_rate_limit_und_abbruch_bei_zugangsfehler(self):
        job, neu = sync.einreihen(self.rest, SyncLauf.Art.BESTELLUNGEN, self.vt)
        self.assertTrue(neu)
        self.assertFalse(sync.einreihen(self.rest, SyncLauf.Art.BESTELLUNGEN, self.vt)[1])  # keine Dublette
        ad = adapter(self.rest, *[("GET", "/orders", Antwort(429, {}))] * 4)
        with mock.patch("apps.shopapi.sync.adapter_fuer", return_value=ad):
            job = queue.sofort_ausfuehren(job)
        self.assertEqual(job.status, Job.Status.WARTEND)  # erneuter Versuch mit Backoff
        self.assertGreater(job.geplant_fuer, timezone.now())
        self.assertEqual(job.versuche, 1)
        lauf = SyncLauf.objects.filter(kanal=self.rest).latest("pk")
        self.assertEqual(lauf.status, SyncLauf.Status.FEHLER)
        self.assertIn("Anfragelimit", lauf.fehler)

        Job.objects.filter(pk=job.pk).update(geplant_fuer=timezone.now())
        ad = adapter(self.rest, ("GET", "/orders", Antwort(403, {"message": "Scope fehlt"})))
        with mock.patch("apps.shopapi.sync.adapter_fuer", return_value=ad):
            job = queue.sofort_ausfuehren(job)
        self.assertEqual(job.status, Job.Status.FEHLER)
        self.assertIn("Zugriff verweigert", job.fehler)

    def test_job_bricht_bei_inaktivem_kanal_und_fehlendem_recht_ab(self):
        job, _ = sync.einreihen(self.rest, SyncLauf.Art.BESTAND, self.lg)
        job = queue.sofort_ausfuehren(job)
        self.assertEqual(job.status, Job.Status.FEHLER)
        self.assertIn("Berechtigung", job.fehler)
        self.rest.aktiv = False
        self.rest.save()
        job, _ = sync.einreihen(self.rest, SyncLauf.Art.BESTAND, self.vt)
        self.assertIn("inaktiv", queue.sofort_ausfuehren(job).fehler)

    def test_verbindungstest_wirft_nicht_und_protokolliert(self):
        ok, text = sync.verbindung_testen(self.rest, self.vt, adapter(self.rest, ("GET", "/ping", Antwort(401, {}))))
        self.assertFalse(ok)
        self.assertIn("HTTP 401", text)
        self.rest.refresh_from_db()
        self.assertFalse(self.rest.letzter_test_ok)
        ok, _ = sync.verbindung_testen(self.rest, self.vt, adapter(self.rest, ("GET", "/ping", Antwort(200, {}))))
        self.assertTrue(ok)
        self.assertEqual(SyncLauf.objects.filter(kanal=self.rest, art=SyncLauf.Art.TEST).count(), 2)


# ------------------------------------------------------------------ Bestellimport

class BestellimportTests(Basis):
    def daten(self, **kw):
        return adapter(self.shopify).normieren(shopify_order(**kw))

    def test_import_brutto_netto_versand_und_idempotenz(self):
        kb, code, faelle = self.importieren(self.shopify, self.daten())
        self.assertEqual((code, faelle, kb.status), (bestellimport.NEU, 0, KanalBestellung.Status.IMPORTIERT))
        a = kb.auftrag
        self.assertEqual(a.quelle, Auftrag.Quelle.MARKTPLATZ)
        self.assertEqual(a.ihre_referenz, "#1001")
        pos = list(a.positionen.order_by("position"))
        self.assertEqual([(p.artikel, p.menge, p.einzelpreis, p.steuersatz) for p in pos],
                         [(self.f5000, D(2), D("100.0000"), D("19.00")),
                          (self.versandartikel, D(1), D("5.0000"), D("19.00"))])
        self.assertEqual(a.summe_netto, D("205.00"))
        self.assertIn("Bitte klingeln", a.bemerkung)
        self.assertTrue(KanalArtikel.objects.filter(kanal=self.shopify, sku="F-5000", artikel=self.f5000).exists())
        kunde = a.partner
        self.assertEqual((kunde.name, kunde.email, kunde.adressen.get().plz),
                         ("Erika Muster", "kaeufer@example.com", "70173"))
        # gleiche Bestellung erneut (Abruf + Webhook) → kein zweiter Auftrag
        kb2, code, _ = self.importieren(self.shopify, self.daten())
        self.assertEqual((kb2.pk, code), (kb.pk, bestellimport.VORHANDEN))
        self.assertEqual(Auftrag.objects.filter(quelle=Auftrag.Quelle.MARKTPLATZ).count(), 1)
        # weitere Bestellung desselben Käufers → derselbe Kunde
        kb3, _, _ = self.importieren(self.shopify, self.daten(oid=1002))
        self.assertEqual(kb3.auftrag.partner, kunde)
        self.assertEqual(Geschaeftspartner.objects.filter(email="kaeufer@example.com").count(), 1)

    def test_rabatt_als_prozent(self):
        kb, _, _ = self.importieren(self.shopify, self.daten(rabatt="23.80", versand=None))
        p = kb.auftrag.positionen.get()
        self.assertEqual((p.einzelpreis, p.rabatt_prozent, p.betrag_netto), (D("100.0000"), D("10.00"), D("180.00")))
        self.assertEqual(kb.rabatt, D("23.80"))

    def test_rabatt_mit_rundungsrest_im_einzelpreis(self):
        kb, _, _ = self.importieren(self.shopify, self.daten(menge=3, preis="9.99", rabatt="1.00", versand=None))
        p = kb.auftrag.positionen.get()
        # 3 × 9,99 brutto − 1,00 = 28,97 brutto = 24,34 netto
        self.assertEqual(p.betrag_netto, D("24.34"))

    def test_sammelkunde_mit_lieferadresse(self):
        mueller = Geschaeftspartner.objects.get(name="Müller Maschinenbau GmbH")
        self.shopify.standard_kunde = mueller
        self.shopify.save()
        kb, _, _ = self.importieren(self.shopify, self.daten())
        self.assertEqual(kb.auftrag.partner, mueller)
        self.assertEqual((kb.auftrag.liefer_name, kb.auftrag.liefer_plz), ("Erika Muster", "70173"))

    def test_unbekannte_sku_klaerfall_zuordnen_und_wiederholen(self):
        kb, code, faelle = self.importieren(self.shopify, self.daten(sku="SHOP-XYZ"))
        self.assertEqual((code, faelle, kb.status), (bestellimport.KLAERUNG, 1, KanalBestellung.Status.KLAERUNG))
        self.assertIsNone(kb.auftrag)
        kf = Klaerfall.objects.get(kanal=self.shopify, status=Klaerfall.Status.OFFEN)
        self.assertEqual((kf.art, kf.sku, kf.kanal_bestellung), (Klaerfall.Art.SKU, "SHOP-XYZ", kb))
        # zweiter Versuch ohne Zuordnung → kein doppelter Klärfall
        self.importieren(self.shopify, self.daten(sku="SHOP-XYZ"))
        self.assertEqual(Klaerfall.objects.filter(kanal=self.shopify).count(), 1)
        KanalArtikel.objects.create(kanal=self.shopify, sku="SHOP-XYZ", artikel=self.f5010)
        ergebnisse = bestellimport.klaerungen_wiederholen(self.shopify)
        self.assertEqual(ergebnisse[0][1], bestellimport.NEU)
        kb.refresh_from_db()
        kf.refresh_from_db()
        self.assertEqual(kb.auftrag.positionen.first().artikel, self.f5010)
        self.assertEqual(kf.status, Klaerfall.Status.ERLEDIGT)

    def test_versandkosten_ohne_versandartikel_und_fremdwaehrung(self):
        self.shopify.versandartikel = None
        self.shopify.save()
        kb, code, _ = self.importieren(self.shopify, self.daten(currency="USD"))
        self.assertEqual(code, bestellimport.KLAERUNG)
        arten = set(kb.klaerfaelle.values_list("art", flat=True))
        self.assertEqual(arten, {Klaerfall.Art.VERSAND, Klaerfall.Art.DATEN})
        self.assertIn("USD", kb.meldung)

    def test_inaktiver_artikel_und_deaktivierte_zuordnung(self):
        art = Artikel.objects.create(artikelnummer="ALT-1", bezeichnung="Alt", art="HANDELSWARE", aktiv=False,
                                     einheit=Einheit.objects.get(code="Stk"),
                                     steuersatz=Steuersatz.objects.get(code="UST19"))
        KanalArtikel.objects.create(kanal=self.shopify, sku="ALT-1", artikel=art)
        kb, _, _ = self.importieren(self.shopify, self.daten(sku="ALT-1", versand=None))
        self.assertEqual(kb.klaerfaelle.get().art, Klaerfall.Art.ARTIKEL)
        KanalArtikel.objects.create(kanal=self.shopify, sku="AUS-1", artikel=self.f5000, aktiv=False)
        kb, _, _ = self.importieren(self.shopify, self.daten(oid=2, sku="AUS-1", versand=None))
        self.assertIn("deaktiviert", kb.klaerfaelle.get().text)

    def test_storno_vor_und_nach_import(self):
        kb, code, _ = self.importieren(self.shopify, self.daten(oid=5, cancelled_at="2026-11-30T12:00:00Z"))
        self.assertEqual((code, kb.status), (bestellimport.IGNORIERT, KanalBestellung.Status.IGNORIERT))
        kb, code, _ = self.importieren(self.shopify, self.daten(oid=6, financial_status="pending"))
        self.assertEqual((code, kb.meldung), (bestellimport.IGNORIERT, "Zahlung ausstehend"))
        kb, _, _ = self.importieren(self.shopify, self.daten(oid=7))
        kb2, code, faelle = self.importieren(self.shopify, self.daten(oid=7, cancelled_at="2026-11-30T12:00:00Z"))
        self.assertEqual((code, faelle), (bestellimport.VORHANDEN, 1))
        self.assertEqual(kb2.klaerfaelle.get().art, Klaerfall.Art.STORNO)
        self.assertEqual(kb2.auftrag.status, Auftrag.Status.ERFASST)  # keine automatische Stornierung

    def test_auto_bestaetigen(self):
        self.shopify.auto_bestaetigen = True
        self.shopify.save()
        kb, _, _ = self.importieren(self.shopify, self.daten())
        kb.auftrag.refresh_from_db()
        self.assertEqual(kb.auftrag.status, Auftrag.Status.BESTAETIGT)

    def test_sync_lauf_protokoll_und_fehlerhafte_bestellung(self):
        defekt = shopify_order(9)
        defekt["line_items"][0]["quantity"] = 0
        ad = adapter(self.shopify, ("GET", "/orders.json", Antwort(200, {"orders": [
            shopify_order(8), defekt, shopify_order(10, sku="UNBEKANNT")]})))
        lauf = sync.bestellungen_synchronisieren(self.shopify, self.vt, adapter=ad)
        self.assertEqual(lauf.status, SyncLauf.Status.TEILWEISE)
        self.assertEqual((lauf.anzahl_ok, lauf.anzahl_klaerfaelle), (1, 2))
        self.assertIn("3 Bestellung(en)", lauf.meldungen[0]["text"])
        self.assertIn("1 neu", lauf.meldungen[0]["text"])
        self.shopify.refresh_from_db()
        self.assertIsNotNone(self.shopify.bestellungen_seit)
        self.assertIsNotNone(self.shopify.letzter_bestellabruf)


# ------------------------------------------------------------------ Bestand und Versand

class BestandVersandTests(Basis):
    def test_bestandsberechnung_reservierung_puffer_und_nur_aenderungen(self):
        self.zugang(self.f5000, 100)
        ka = KanalArtikel.objects.create(kanal=self.rest, sku="F-5000", artikel=self.f5000)
        basis = abgleich.verfuegbare_mengen(self.rest, [self.f5000.pk])[self.f5000.pk]
        self.assertGreaterEqual(basis, 100)
        VS.auftrag_anlegen(Geschaeftspartner.objects.get(name="Autoteile Weber AG"),
                           [{"artikel": self.f5000, "menge": D(3)}], self.vt)  # Reservierung
        self.rest.bestand_puffer = D("2.5")
        self.rest.save()
        erwartet = basis - 3 - 3  # Puffer 2,5 → abgerundet auf ganze Stück
        self.assertEqual(abgleich.verfuegbare_mengen(self.rest, [self.f5000.pk])[self.f5000.pk], erwartet)
        # Lagerort ohne Bestand → 0 (nie negativ)
        self.rest.lagerort = Lagerort.objects.exclude(pk=self.fl.pk).filter(
            bestaende__isnull=True).first() or Lagerort.objects.create(code="LEER", bezeichnung="Leer")
        self.assertEqual(abgleich.verfuegbare_mengen(self.rest, [self.f5000.pk])[self.f5000.pk], 0)
        self.rest.lagerort = None

        ad = adapter(self.rest, ("POST", "/inventory", Antwort(200, {})))
        lauf = sync.bestand_synchronisieren(self.rest, adapter=ad)
        self.assertEqual((lauf.status, lauf.anzahl_ok), (SyncLauf.Status.OK, 1))
        self.assertEqual(ad.session.aufrufe[0]["json"]["items"], [{"sku": "F-5000", "quantity": int(erwartet)}])
        ka.refresh_from_db()
        self.assertEqual(ka.letzter_bestand, erwartet)
        # unverändert → nichts zu melden; Vollabgleich meldet trotzdem
        self.assertEqual(abgleich.bestand_eintraege(self.rest), [])
        self.assertEqual(len(abgleich.bestand_eintraege(self.rest, voll=True)), 1)

    def test_abgelehnte_bestandsmeldung_wird_klaerfall(self):
        KanalArtikel.objects.create(kanal=self.rest, sku="F-5010", artikel=self.f5010)
        ad = adapter(self.rest, ("POST", "/inventory", Antwort(200, {"errors": {"F-5010": "SKU gesperrt"}})))
        lauf = sync.bestand_synchronisieren(self.rest, adapter=ad)
        self.assertEqual((lauf.status, lauf.anzahl_fehler), (SyncLauf.Status.TEILWEISE, 1))
        kf = Klaerfall.objects.get(kanal=self.rest, art=Klaerfall.Art.BESTAND)
        self.assertIn("SKU gesperrt", kf.text)
        # nächster Lauf erfolgreich → Klärfall erledigt (fehlerhafte Zuordnung wird erneut gemeldet)
        sync.bestand_synchronisieren(self.rest, adapter=adapter(self.rest, ("POST", "/inventory", Antwort(200, {}))))
        kf.refresh_from_db()
        self.assertEqual(kf.status, Klaerfall.Status.ERLEDIGT)

    def _gelieferte_bestellung(self, kanal, externe_id="V-1"):
        self.zugang(self.f5000, 10)
        daten = {"externe_id": externe_id, "nummer": externe_id, "waehrung": "EUR", "preise_brutto": True,
                 "kunde": {"name": "Versand Kunde", "email": "versand@example.com", "plz": "12345", "ort": "X",
                           "strasse": "Y 1", "land": "DE"},
                 "positionen": [{"sku": "F-5000", "menge": "1", "preis": "119", "rabatt": "0",
                                 "externe_id": "L1"}], "versandkosten": "0"}
        kb, code, _ = self.importieren(kanal, daten)
        self.assertEqual(code, bestellimport.NEU)
        VS.auftrag_bestaetigen(kb.auftrag, self.vt)
        lf = VS.lieferung_anlegen(kb.auftrag, None, self.lg)
        with self.captureOnCommitCallbacks(execute=True):
            VS.warenausgang_buchen(lf, self.lg)
        return kb, lf

    def test_versandmeldung_wartet_auf_tracking_und_wird_gemeldet(self):
        kb, lf = self._gelieferte_bestellung(self.rest)
        vm = Versandmeldung.objects.get(lieferung=lf)
        self.assertEqual((vm.status, vm.kanal_bestellung, vm.versanddienstleister),
                         (Versandmeldung.Status.WARTET, kb, "DHL"))
        self.assertFalse(Job.objects.filter(typ="shopapi.versand").exists())
        with self.assertRaises(ValueError):
            abgleich.tracking_erfassen(vm, "")
        with self.captureOnCommitCallbacks(execute=True):
            abgleich.tracking_erfassen(vm, "00340434161234567890", "DHL", self.vt)
        job = Job.objects.get(typ="shopapi.versand", status=Job.Status.WARTEND)
        ad = adapter(self.rest, ("POST", f"/orders/{kb.externe_id}/shipment", Antwort(204)))
        with mock.patch("apps.shopapi.sync.adapter_fuer", return_value=ad):
            job = queue.sofort_ausfuehren(job)
        self.assertEqual(job.status, Job.Status.ERLEDIGT, job.fehler)
        vm.refresh_from_db()
        self.assertEqual(vm.status, Versandmeldung.Status.GEMELDET)
        self.assertEqual(ad.session.aufrufe[0]["json"], {"carrier": "DHL", "tracking_number": "00340434161234567890"})
        with self.assertRaises(ValueError):
            abgleich.tracking_erfassen(vm, "neu")

    def test_versand_ohne_tracking_sofort_bereit(self):
        self.rest.versand_ohne_tracking = True
        self.rest.save()
        _, lf = self._gelieferte_bestellung(self.rest)
        self.assertEqual(lf.versandmeldung.status, Versandmeldung.Status.BEREIT)
        self.assertTrue(Job.objects.filter(typ="shopapi.versand", eindeutig=f"shopapi:versand:{self.rest.pk}").exists())

    def test_versandmeldung_fehler_wiederholbar_und_endgueltig(self):
        kb, lf = self._gelieferte_bestellung(self.rest)
        vm = lf.versandmeldung
        abgleich.tracking_erfassen(vm, "T-1")
        ad = adapter(self.rest, *[("POST", "/shipment", Antwort(500, {}))] * 4)
        with self.assertRaises(VerbindungsFehler):
            sync.versand_synchronisieren(self.rest, adapter=ad)
        vm.refresh_from_db()
        self.assertEqual((vm.status, vm.versuche), (Versandmeldung.Status.BEREIT, 1))
        ad = adapter(self.rest, ("POST", "/shipment", Antwort(400, {"message": "Bestellung bereits versendet"})))
        lauf = sync.versand_synchronisieren(self.rest, adapter=ad)
        vm.refresh_from_db()
        self.assertEqual(vm.status, Versandmeldung.Status.FEHLER)
        self.assertEqual(lauf.status, SyncLauf.Status.TEILWEISE)
        self.assertTrue(Klaerfall.objects.filter(art=Klaerfall.Art.VERSANDMELDUNG, kanal_bestellung=kb).exists())
        # neue Trackingnummer → erneut bereit
        abgleich.tracking_erfassen(vm, "T-2")
        vm.refresh_from_db()
        self.assertEqual((vm.status, vm.versuche), (Versandmeldung.Status.BEREIT, 0))

    def test_ohne_versandmeldung_am_kanal_keine_meldung(self):
        self.rest.versand_melden = False
        self.rest.save()
        _, lf = self._gelieferte_bestellung(self.rest)
        self.assertFalse(Versandmeldung.objects.filter(lieferung=lf).exists())

    def test_planer_reiht_faellige_laeufe_ein(self):
        Zeitplan.objects.filter(typ="shopapi.planer").delete()
        queue.standard_zeitplaene_anlegen()
        zp = Zeitplan.objects.get(typ="shopapi.planer")
        self.assertTrue(zp.aktiv)
        self.assertEqual(zp.intervall_minuten, 5)
        jobs = sync.faellige_einreihen()
        typen = sorted(j.typ for j in jobs)
        self.assertEqual(typen, ["shopapi.bestand", "shopapi.bestand", "shopapi.bestellungen", "shopapi.bestellungen"])
        self.assertEqual(sync.faellige_einreihen(), [])  # laufen bereits
        Job.objects.all().delete()
        Verkaufskanal.objects.update(letzter_bestellabruf=timezone.now(), letzter_bestandsabgleich=timezone.now())
        self.assertEqual(sync.faellige_einreihen(), [])
        self.assertEqual(len(sync.faellige_einreihen(timezone.now() + timedelta(minutes=16))), 2)
        job, _ = queue.einreihen("shopapi.planer")
        self.assertEqual(queue.sofort_ausfuehren(job).status, Job.Status.ERLEDIGT)


# ------------------------------------------------------------------ Zugangsdaten, Webhook

class ZugangsdatenTests(Basis):
    def test_verschluesselt_gespeichert_und_audit_maskiert(self):
        with connection.cursor() as c:
            c.execute(f"SELECT zugangstoken, webhook_geheimnis FROM {Verkaufskanal._meta.db_table} WHERE id = %s",
                      [self.shopify.pk])
            roh = c.fetchone()
        self.assertNotIn("shpat_geheim123", roh[0])
        self.assertNotIn("whsec_test", roh[1])
        self.assertEqual(Verkaufskanal.objects.get(pk=self.shopify.pk).token(), "shpat_geheim123")
        eintraege = AuditLog.objects.filter(app_label="shopapi", objekt_id=str(self.shopify.pk))
        self.assertTrue(eintraege.exists())
        for e in eintraege:
            self.assertNotIn("shpat_geheim123", json.dumps(e.aenderungen))

    def test_umgebungsvariablen_haben_vorrang(self):
        self.shopify.env_praefix = "ERP_KANAL_TEST"
        with mock.patch.dict(os.environ, {"ERP_KANAL_TEST_TOKEN": "aus-env", "ERP_KANAL_TEST_WEBHOOK_SECRET": "wh"}):
            self.assertEqual((self.shopify.token(), self.shopify.webhook_secret()), ("aus-env", "wh"))
        self.assertEqual(self.shopify.token(), "shpat_geheim123")

    def test_validierung_je_kanaltyp(self):
        k = Verkaufskanal(name="A", typ=Verkaufskanal.Typ.AMAZON, env_praefix="falsch-1")
        with self.assertRaises(ValidationError) as cm:
            k.full_clean()
        for feld in ("konto_kennung", "client_id", "marktplatz_id", "env_praefix"):
            self.assertIn(feld, cm.exception.message_dict)
        with self.assertRaises(ValidationError):
            Verkaufskanal(name="S", typ=Verkaufskanal.Typ.SHOPIFY).full_clean()
        Verkaufskanal(name="E", typ=Verkaufskanal.Typ.EBAY, client_id="x").full_clean()


class WebhookTests(Basis):
    def url(self, kanal=None):
        return reverse("shopapi:webhook_shopify", args=[(kanal or self.shopify).pk])

    def senden(self, body, secret="whsec_test", thema="orders/create", kanal=None):
        sig = base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()
        return self.client.post(self.url(kanal), data=body, content_type="application/json",
                                HTTP_X_SHOPIFY_HMAC_SHA256=sig, HTTP_X_SHOPIFY_TOPIC=thema)

    def test_gueltige_signatur_importiert_einmal(self):
        body = json.dumps(shopify_order(4711)).encode()
        r = self.senden(body)
        self.assertEqual(r.status_code, 200)
        kb = KanalBestellung.objects.get(kanal=self.shopify, externe_id="4711")
        self.assertIsNotNone(kb.auftrag)
        self.assertEqual(self.senden(body, thema="orders/updated").status_code, 200)
        self.assertEqual(KanalBestellung.objects.filter(externe_id="4711").count(), 1)
        self.assertEqual(Auftrag.objects.filter(kanal_bestellung__externe_id="4711").count(), 1)
        self.assertTrue(SyncLauf.objects.filter(kanal=self.shopify, art=SyncLauf.Art.WEBHOOK).exists())

    def test_ungueltige_signatur_und_sonderfaelle(self):
        body = json.dumps(shopify_order(4712)).encode()
        self.assertEqual(self.senden(body, secret="falsch").status_code, 401)
        r = self.client.post(self.url(), data=body, content_type="application/json")
        self.assertEqual(r.status_code, 401)  # ohne Signatur
        self.assertFalse(KanalBestellung.objects.filter(externe_id="4712").exists())
        self.assertEqual(self.senden(body, thema="products/update").content.decode(), "Ignoriert.")
        self.assertEqual(self.senden(b"kein json").status_code, 400)
        self.assertEqual(self.senden(body, kanal=self.rest).status_code, 404)  # kein Shopify-Kanal
        self.shopify.aktiv = False
        self.shopify.save()
        self.assertEqual(self.senden(body).status_code, 404)

    def test_ohne_webhook_geheimnis_abgewiesen(self):
        self.shopify.webhook_geheimnis = ""
        self.shopify.save()
        self.assertEqual(self.senden(json.dumps(shopify_order(1)).encode(), secret="").status_code, 401)


# ------------------------------------------------------------------ Oberfläche, Rechte, API

class OberflaecheTests(Basis):
    def test_seiten_fuer_vertrieb(self):
        kb, _, _ = bestellimport.bestellung_verarbeiten(self.shopify, adapter(self.shopify).normieren(
            shopify_order(sku="UNBEKANNT")))
        lauf = sync.verbindung_testen(self.rest, self.vt, adapter(self.rest, ("GET", "/ping", Antwort(200, {}))))
        self.assertTrue(lauf[0])
        self.client.force_login(self.vt)
        kf = Klaerfall.objects.get(kanal_bestellung=kb)
        seiten = [reverse("shopapi:index"), reverse("shopapi:kanal_neu"),
                  reverse("shopapi:kanal_detail", args=[self.shopify.pk]),
                  reverse("shopapi:kanal_bearbeiten", args=[self.shopify.pk]),
                  reverse("shopapi:zuordnungen"), reverse("shopapi:zuordnung_neu"), reverse("shopapi:bestellungen"),
                  reverse("shopapi:bestellung_detail", args=[kb.pk]), reverse("shopapi:laeufe"),
                  reverse("shopapi:lauf_detail", args=[SyncLauf.objects.latest("pk").pk]),
                  reverse("shopapi:klaerfaelle"), reverse("shopapi:klaerfall_zuordnen", args=[kf.pk]),
                  reverse("shopapi:versandmeldungen")]
        for url in seiten:
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertNotContains(r, "shpat_geheim123")
            self.assertNotContains(r, "whsec_test")
        self.assertContains(self.client.get(reverse("shopapi:kanal_detail", args=[self.shopify.pk])),
                            f"/marktplaetze/webhook/shopify/{self.shopify.pk}/")

    def test_klaerfall_zuordnen_uebernimmt_bestellung(self):
        kb, _, _ = bestellimport.bestellung_verarbeiten(self.shopify, adapter(self.shopify).normieren(
            shopify_order(sku="NEU-SKU")))
        kf = Klaerfall.objects.get(kanal_bestellung=kb)
        self.client.force_login(self.vt)
        r = self.client.post(reverse("shopapi:klaerfall_zuordnen", args=[kf.pk]), {"artikel": self.f5010.pk})
        self.assertEqual(r.status_code, 302)
        kb.refresh_from_db()
        self.assertEqual(kb.status, KanalBestellung.Status.IMPORTIERT)
        self.assertTrue(KanalArtikel.objects.filter(kanal=self.shopify, sku="NEU-SKU", artikel=self.f5010).exists())

    def test_kanal_anlegen_geheimnis_bleibt_bei_leerem_feld(self):
        self.client.force_login(self.vt)
        daten = {"name": "REST 2", "typ": "REST", "aktiv": "on", "basis_url": "https://x.example.com",
                 "zugangstoken": "neu-geheim", "versanddienstleister": "DHL", "intervall_bestellungen": 15,
                 "intervall_bestand": 60, "bestand_puffer": "0", "preise_brutto": "on", "bestand_sync_aktiv": "on",
                 "versand_melden": "on"}
        r = self.client.post(reverse("shopapi:kanal_neu"), daten)
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["form"].errors)
        k = Verkaufskanal.objects.get(name="REST 2")
        self.assertEqual(k.token(), "neu-geheim")
        daten["zugangstoken"] = ""
        daten["intervall_bestellungen"] = 30
        self.assertEqual(self.client.post(reverse("shopapi:kanal_bearbeiten", args=[k.pk]), daten).status_code, 302)
        k.refresh_from_db()
        self.assertEqual((k.token(), k.intervall_bestellungen), ("neu-geheim", 30))

    def test_manuell_synchronisieren_reiht_job_ein(self):
        self.client.force_login(self.vt)
        r = self.client.post(reverse("shopapi:kanal_synchronisieren", args=[self.rest.pk]), {"art": "bestand_voll"})
        self.assertEqual(r.status_code, 302)
        job = Job.objects.get(typ="shopapi.bestand")
        self.assertEqual((job.parameter, job.erstellt_von), ({"kanal": self.rest.pk, "voll": True}, self.vt))

    def test_rechte(self):
        self.client.force_login(self.lg)  # Lagerist: kein Recht im Modul
        self.assertEqual(self.client.get(reverse("shopapi:index")).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/marktplaetze/kanaele/").status_code, 403)
        self.client.force_login(self.gast)  # nur lesen
        self.assertEqual(self.client.get(reverse("shopapi:index")).status_code, 200)
        self.assertEqual(self.client.post(reverse("shopapi:kanal_synchronisieren", args=[self.rest.pk]),
                                          {"art": "bestellungen"}).status_code, 403)
        self.assertEqual(self.client.post(f"/api/v1/marktplaetze/kanaele/{self.rest.pk}/testen/").status_code, 403)
        self.assertEqual(self.client.get(reverse("shopapi:kanal_neu")).status_code, 403)
        self.assertFalse(Job.objects.exists())
        self.client.force_login(self.vt)  # Vertrieb: kein Löschrecht
        self.assertEqual(self.client.post(reverse("shopapi:kanal_loeschen", args=[self.rest.pk])).status_code, 403)
        self.assertEqual(self.client.delete(f"/api/v1/marktplaetze/kanaele/{self.rest.pk}/").status_code, 403)

    def test_bestehende_shop_api_unveraendert(self):
        # die Shop-REST-API (Token je Shop) bleibt unter den bisherigen Adressen erreichbar
        for url in ("/api/v1/shop/artikel/", "/api/v1/shop/bestellungen/", "/api/v1/shop/bestaende/"):
            self.assertIn(self.client.get(url).status_code, (401, 403), url)

    def test_widget_shop_sync_status(self):
        SyncLauf.objects.create(kanal=self.rest, art=SyncLauf.Art.BESTELLUNGEN, status=SyncLauf.Status.FEHLER)
        Klaerfall.objects.create(kanal=self.rest, art=Klaerfall.Art.SKU, text="x")
        self.client.force_login(self.vt)
        r = self.client.get(reverse("core:dashboard_widget", args=["shop_sync_status"]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Fehlgeschlagen (24 h)")
        self.assertContains(r, "Klärfälle")
        self.client.force_login(self.lg)  # ohne Modulrecht nicht verfügbar
        self.assertNotEqual(self.client.get(reverse("core:dashboard_widget", args=["shop_sync_status"])).status_code,
                            200)


class ApiTests(Basis):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.vt)

    def test_kanaele_ohne_geheimnisse(self):
        r = self.client.get("/api/v1/marktplaetze/kanaele/")
        self.assertEqual(r.status_code, 200)
        text = r.content.decode()
        self.assertNotIn("shpat_geheim123", text)
        self.assertNotIn("whsec_test", text)
        k = next(x for x in r.json()["results"] if x["id"] == self.shopify.pk)
        self.assertNotIn("zugangstoken", k)
        self.assertEqual((k["zugangstoken_gesetzt"], k["client_secret_gesetzt"], k["webhook_geheimnis_gesetzt"]),
                         (True, False, True))

    def test_kanal_anlegen_validierung_und_synchronisieren(self):
        r = self.client.post("/api/v1/marktplaetze/kanaele/", {"name": "Amazon", "typ": "AMAZON"},
                             content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("marktplatz_id", r.json())
        r = self.client.post("/api/v1/marktplaetze/kanaele/", {
            "name": "Amazon", "typ": "AMAZON", "konto_kennung": "S1", "client_id": "c", "marktplatz_id": "A1PA6795UKMFR9",
            "client_secret": "geheim-lwa", "zugangstoken": "Atzr|x"}, content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertNotIn("geheim-lwa", r.content.decode())
        self.assertTrue(r.json()["client_secret_gesetzt"])
        k = Verkaufskanal.objects.get(name="Amazon")
        self.assertEqual(k.secret(), "geheim-lwa")
        r = self.client.post(f"/api/v1/marktplaetze/kanaele/{k.pk}/synchronisieren/", {"art": "bestellungen"},
                             content_type="application/json")
        self.assertEqual(r.status_code, 202)
        self.assertEqual(Job.objects.get(pk=r.json()["job"]).typ, "shopapi.bestellungen")
        r = self.client.post(f"/api/v1/marktplaetze/kanaele/{k.pk}/synchronisieren/", {"art": "unsinn"},
                             content_type="application/json")
        self.assertEqual(r.status_code, 400)

    def test_kanal_testen_ueber_api(self):
        with mock.patch("apps.shopapi.sync.adapter_fuer",
                        return_value=adapter(self.rest, ("GET", "/ping", Antwort(200, {})))):
            r = self.client.post(f"/api/v1/marktplaetze/kanaele/{self.rest.pk}/testen/")
        self.assertEqual(r.json()["ok"], True)

    def test_bestellungen_klaerfaelle_versand_und_zuordnungen(self):
        kb, _, _ = bestellimport.bestellung_verarbeiten(self.shopify, adapter(self.shopify).normieren(
            shopify_order(sku="API-SKU")))
        r = self.client.get("/api/v1/marktplaetze/bestellungen/", {"status": "KLAERUNG"})
        self.assertEqual([b["id"] for b in r.json()["results"]], [kb.pk])
        kf = Klaerfall.objects.get(kanal_bestellung=kb)
        self.assertEqual(self.client.get("/api/v1/marktplaetze/klaerfaelle/", {"art": "SKU"}).json()["count"], 1)
        r = self.client.post("/api/v1/marktplaetze/zuordnungen/", {"kanal": self.shopify.pk, "sku": "API-SKU",
                                                                   "artikel": self.f5000.pk},
                             content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        r = self.client.post("/api/v1/marktplaetze/zuordnungen/", {"kanal": self.shopify.pk, "sku": "API-SKU",
                                                                   "artikel": self.f5000.pk},
                             content_type="application/json")
        self.assertEqual(r.status_code, 400)  # Dublette
        r = self.client.post(f"/api/v1/marktplaetze/bestellungen/{kb.pk}/wiederholen/")
        self.assertEqual((r.status_code, r.json()["status"]), (200, "IMPORTIERT"))
        self.assertEqual(self.client.post(f"/api/v1/marktplaetze/bestellungen/{kb.pk}/wiederholen/").status_code, 409)
        kf.refresh_from_db()
        self.assertEqual(kf.status, Klaerfall.Status.ERLEDIGT)
        self.assertEqual(self.client.get("/api/v1/marktplaetze/laeufe/").status_code, 200)

    def test_klaerfall_erledigen_und_tracking(self):
        kf = Klaerfall.objects.create(kanal=self.rest, art=Klaerfall.Art.BESTAND, text="x", sku="S")
        r = self.client.post(f"/api/v1/marktplaetze/klaerfaelle/{kf.pk}/erledigen/")
        self.assertEqual(r.json()["status"], "ERLEDIGT")
        lager.buchen(lager.Art.ZUGANG, self.f5000, 5, nach=(self.fl, None, Bestandsart.FREI), preis=D("5"))
        kb, _, _ = bestellimport.bestellung_verarbeiten(self.rest, {
            "externe_id": "T1", "positionen": [{"sku": "F-5000", "menge": "1", "preis": "10"}],
            "kunde": {"name": "API Kunde", "email": "api@example.com"}, "waehrung": "EUR"})
        VS.auftrag_bestaetigen(kb.auftrag, self.vt)
        lf = VS.warenausgang_buchen(VS.lieferung_anlegen(kb.auftrag, None, self.lg), self.lg)
        vm = lf.versandmeldung
        url = f"/api/v1/marktplaetze/versandmeldungen/{vm.pk}/tracking/"
        r = self.client.post(url, {"trackingnummer": "", "versanddienstleister": "DPD"},
                             content_type="application/json")
        self.assertEqual(r.status_code, 409)
        r = self.client.post(url, {"trackingnummer": "DPD-1", "versanddienstleister": "DPD"},
                             content_type="application/json")
        self.assertEqual((r.status_code, r.json()["status"], r.json()["trackingnummer"]), (200, "BEREIT", "DPD-1"))
