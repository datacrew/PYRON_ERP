"""Shopify – Admin REST API (Version konfigurierbar, Vorgabe 2024-10) und GraphQL für die SKU-Suche.

Dokumentation: https://shopify.dev/docs/api/admin-rest
* Bestellungen: GET /admin/api/{v}/orders.json?status=any&updated_at_min=… (Paginierung über Link-Header)
* Bestand: POST /admin/api/{v}/inventory_levels/set.json (location_id, inventory_item_id, available)
* Versand: GET /orders/{id}/fulfillment_orders.json → POST /fulfillments.json mit tracking_info
* Webhooks: HMAC-SHA256 des Rohinhalts mit dem App-Secret, Base64, Kopfzeile X-Shopify-Hmac-Sha256
Authentifizierung: Kopfzeile X-Shopify-Access-Token (Admin-API-Token einer Custom App).
"""
import base64
import hashlib
import hmac

from . import registrieren
from .base import KanalAdapter, KanalFehler, ZugangFehler, adresse, bestellung, betrag, position, satz_aus_anteil

STANDARD_VERSION = "2024-10"
NICHT_IMPORTIEREN = {"pending": "Zahlung ausstehend", "voided": "Zahlung storniert"}


@registrieren
class ShopifyAdapter(KanalAdapter):
    typ = "SHOPIFY"
    name = "Shopify"

    @property
    def basis(self):
        url = (self.kanal.basis_url or "").rstrip("/")
        return f"{url}/admin/api/{self.kanal.api_version or STANDARD_VERSION}"

    def kopfzeilen(self):
        return {"X-Shopify-Access-Token": self._token_pflicht()}

    def verbindung_testen(self):
        shop = self.json("GET", f"{self.basis}/shop.json").get("shop") or {}
        return f"Verbunden mit Shop „{shop.get('name', '?')}“ ({shop.get('myshopify_domain', '')})."

    # ------------------------------------------------------------ Bestellungen
    def bestellungen_abrufen(self, seit):
        url = f"{self.basis}/orders.json"
        params = {"status": "any", "limit": 250, "order": "updated_at asc"}
        if seit:
            params["updated_at_min"] = seit.isoformat()
        ergebnis = []
        while url:
            antwort = self.anfrage("GET", url, params=params)
            ergebnis += [self.normieren(o) for o in (antwort.json().get("orders") or [])]
            url = (antwort.links.get("next") or {}).get("url")
            params = None  # die Folge-URL enthält page_info und limit bereits
        return ergebnis

    @staticmethod
    def _adresse(a, email="", telefon=""):
        if not a:
            return None
        name = a.get("name") or " ".join(x for x in (a.get("first_name"), a.get("last_name")) if x)
        if a.get("company"):
            name = f"{a['company']} ({name})" if name else a["company"]
        return adresse(name=name, strasse=a.get("address1", ""), zusatz=a.get("address2") or "", plz=a.get("zip", ""),
                       ort=a.get("city", ""), land=a.get("country_code") or "DE", email=email,
                       telefon=a.get("phone") or telefon)

    def normieren(self, o):
        kunde_roh = o.get("customer") or {}
        email = o.get("email") or kunde_roh.get("email") or ""
        telefon = o.get("phone") or kunde_roh.get("phone") or ""
        rechnung = self._adresse(o.get("billing_address"), email, telefon) or self._adresse(
            o.get("shipping_address"), email, telefon) or adresse(
            name=" ".join(x for x in (kunde_roh.get("first_name"), kunde_roh.get("last_name")) if x),
            email=email, telefon=telefon)
        lieferung = self._adresse(o.get("shipping_address"), email, telefon)
        positionen = []
        for li in o.get("line_items") or []:
            steuern = li.get("tax_lines") or []
            rabatt = sum((betrag(d.get("amount")) for d in li.get("discount_allocations") or []), betrag(0))
            positionen.append(position(
                li.get("sku") or "", li.get("quantity"), li.get("price"), bezeichnung=li.get("name") or li.get("title"),
                steuersatz=satz_aus_anteil(steuern[0].get("rate")) if steuern else None, rabatt=rabatt,
                externe_id=li.get("id"), listing_id=li.get("variant_id") or ""))
        versand = betrag(0)
        versand_satz = None
        for sl in o.get("shipping_lines") or []:
            versand += betrag(sl.get("discounted_price") if sl.get("discounted_price") is not None else sl.get("price"))
            if versand_satz is None and sl.get("tax_lines"):
                versand_satz = satz_aus_anteil(sl["tax_lines"][0].get("rate"))
        return bestellung(
            o.get("id"), nummer=o.get("name") or o.get("order_number"), datum=o.get("created_at") or "",
            waehrung=o.get("currency") or "EUR", kunde=rechnung, lieferadresse=lieferung, positionen=positionen,
            versandkosten=versand, versand_steuersatz=versand_satz, preise_brutto=bool(o.get("taxes_included", True)),
            storniert=bool(o.get("cancelled_at")), ueberspringen=NICHT_IMPORTIEREN.get(o.get("financial_status"), ""),
            bemerkung=o.get("note") or "", summe=o.get("total_price"))

    # ------------------------------------------------------------ Bestand
    def _inventory_item(self, sku):
        abfrage = ("query($q: String!) { productVariants(first: 2, query: $q) "
                   "{ edges { node { sku inventoryItem { id } } } } }")
        daten = self.json("POST", f"{self.basis}/graphql.json", json={"query": abfrage, "variables": {"q": f"sku:{sku}"}})
        if daten.get("errors"):
            raise KanalFehler(f"Shopify: SKU-Suche fehlgeschlagen: {self._fehlertext_liste(daten['errors'])}")
        knoten = [e["node"] for e in (daten.get("data") or {}).get("productVariants", {}).get("edges", [])
                  if e.get("node", {}).get("sku") == sku]
        if not knoten:
            raise KanalFehler(f"SKU „{sku}“ ist in Shopify nicht vorhanden.")
        if len(knoten) > 1:
            raise KanalFehler(f"SKU „{sku}“ ist in Shopify mehrfach vergeben – bitte Inventory-Item-ID eintragen.")
        return knoten[0]["inventoryItem"]["id"].rsplit("/", 1)[-1]

    @staticmethod
    def _fehlertext_liste(fehler):
        return "; ".join(str(f.get("message", f)) if isinstance(f, dict) else str(f) for f in fehler[:3])

    def bestand_melden(self, eintraege):
        if not self.kanal.standort_id:
            raise KanalFehler("Für Shopify ist die Location-ID („Lagerstandort im Kanal“) nicht hinterlegt.")
        ergebnis = {}
        for ka, menge in eintraege:
            try:
                if not ka.listing_id:
                    ka.listing_id = self._inventory_item(ka.sku)  # wird von der Synchronisation gespeichert
                self.json("POST", f"{self.basis}/inventory_levels/set.json",
                          json={"location_id": int(self.kanal.standort_id), "inventory_item_id": int(ka.listing_id),
                                "available": int(menge)})
                ergebnis[ka.sku] = None
            except ZugangFehler:
                raise
            except KanalFehler as exc:
                if exc.wiederholbar:
                    raise
                ergebnis[ka.sku] = str(exc)
            except ValueError:
                ergebnis[ka.sku] = "Location-ID bzw. Inventory-Item-ID ist keine Zahl."
        return ergebnis

    # ------------------------------------------------------------ Versand
    def versand_melden(self, kanal_bestellung, trackingnummer, dienstleister):
        fos = self.json("GET", f"{self.basis}/orders/{kanal_bestellung.externe_id}/fulfillment_orders.json")
        offen = [fo["id"] for fo in fos.get("fulfillment_orders") or []
                 if fo.get("status") in ("open", "in_progress", "scheduled")]
        if not offen:
            raise KanalFehler("Shopify: keine offenen Fulfillment-Aufträge – Bestellung wurde bereits als versendet "
                              "gemeldet oder storniert.")
        daten = {"fulfillment": {"line_items_by_fulfillment_order": [{"fulfillment_order_id": i} for i in offen],
                                 "notify_customer": True}}
        if trackingnummer:
            daten["fulfillment"]["tracking_info"] = {"number": trackingnummer, "company": dienstleister or ""}
        self.json("POST", f"{self.basis}/fulfillments.json", json=daten)

    # ------------------------------------------------------------ Webhook
    def webhook_pruefen(self, rohdaten, kopfzeilen):
        geheim = self.kanal.webhook_secret()
        signatur = kopfzeilen.get("X-Shopify-Hmac-Sha256") or ""
        if not geheim or not signatur:
            return False
        erwartet = base64.b64encode(hmac.new(geheim.encode(), rohdaten, hashlib.sha256).digest()).decode()
        return hmac.compare_digest(erwartet, signatur.strip())
