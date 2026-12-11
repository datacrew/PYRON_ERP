"""Austauschbare Adapter für Versanddienstleister (P5 Feature E1).

Jeder Adapter bietet ``anlegen(auftrag) → Ergebnis``, ``stornieren(sendungsnummer)`` und
``verfolgen(sendungsnummer) → [Ereignis]``. Fehler werden einheitlich als Fachfehler gemeldet:
``AdresseUngueltig`` (Adresse abgelehnt), ``Zeitueberschreitung`` (keine Antwort innerhalb ``ERP_VERSAND_TIMEOUT``),
``DienstleisterFehler`` (Verbindung, Anmeldung, unerwartete Antwort).

* ``MockAdapter`` (Standard) – ohne Netzwerk: prüft die Adresse, erzeugt eine deterministische Sendungsnummer
  und überlässt das Etikett der A2-Vorlage. Für Test, Schulung und Demo.
* ``DHLAdapter`` – DHL Parcel DE Shipping API v2 (REST, Basic-Auth + ``dhl-api-key``), Etikett als PDF/ZPL.
* ``DPDAdapter`` – DPD Cloud Webservice (REST/JSON, Partner- und Benutzer-Token).
* ``UPSAdapter`` – UPS Shipping/Tracking API (OAuth Client-Credentials).
* ``GLSAdapter`` – GLS ShipIT (REST/JSON, Basic-Auth).

Die HTTP-Adapter sind dünne Abbildungen der jeweiligen Schnittstelle und laufen standardmäßig gegen die Sandbox.
Sie sind vollständig gegen gemockte Antworten getestet, aber nicht gegen die Live-Systeme der Dienstleister –
vor dem Produktivbetrieb mit den eigenen Zugangsdaten in der Sandbox abnehmen (siehe INSTALLATION.md).
Geheimnisse werden nie geloggt; Fehlermeldungen enthalten höchstens den HTTP-Status und die Fehlermeldung des
Dienstleisters.
"""
import base64
import hashlib
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal

from django.conf import settings
from django.utils import timezone

from .models import AdresseUngueltig, DienstleisterFehler, Trackingereignis, Versanddienstleister, Zeitueberschreitung

log = logging.getLogger(__name__)

ISO3 = {"DE": "DEU", "AT": "AUT", "CH": "CHE", "FR": "FRA", "NL": "NLD", "BE": "BEL", "LU": "LUX", "DK": "DNK",
        "PL": "POL", "CZ": "CZE", "IT": "ITA", "ES": "ESP", "SE": "SWE", "GB": "GBR", "US": "USA", "PT": "PRT",
        "IE": "IRL", "FI": "FIN", "NO": "NOR", "HU": "HUN", "SK": "SVK", "SI": "SVN", "HR": "HRV", "RO": "ROU",
        "BG": "BGR", "GR": "GRC", "EE": "EST", "LV": "LVA", "LT": "LTU"}
PLZ_MUSTER = {"DE": r"\d{5}", "AT": r"\d{4}", "CH": r"\d{4}", "NL": r"\d{4} ?[A-Za-z]{2}", "FR": r"\d{5}",
              "BE": r"\d{4}", "DK": r"\d{4}", "PL": r"\d{2}-\d{3}", "IT": r"\d{5}", "ES": r"\d{5}",
              "LU": r"(L-)?\d{4}", "CZ": r"\d{3} ?\d{2}"}


@dataclass
class Adresse:
    name: str
    strasse: str
    plz: str
    ort: str
    land: str = "DE"
    zusatz: str = ""
    email: str = ""
    telefon: str = ""

    def strasse_hausnummer(self):
        """„Musterweg 12a“ → („Musterweg“, „12a“); ohne erkennbare Hausnummer bleibt diese leer."""
        m = re.match(r"^(.*?)[\s,]+(\d+\s?[a-zA-Z]?(?:\s?[-/]\s?\d+\s?[a-zA-Z]?)?)$", self.strasse.strip())
        return (m.group(1).strip(), m.group(2).replace(" ", "")) if m else (self.strasse.strip(), "")


@dataclass
class Paket:
    gewicht_kg: Decimal
    laenge_cm: int = None
    breite_cm: int = None
    hoehe_cm: int = None


@dataclass
class Auftrag:
    referenz: str
    produkt: str
    absender: Adresse
    empfaenger: Adresse
    pakete: list
    etikett_format: str = "PDF"


@dataclass
class Ergebnis:
    sendungsnummer: str
    paketnummern: list
    etikett: bytes = None           # None = Etikett lokal über die A2-Vorlage erzeugen
    etikett_format: str = "PDF"
    antwort: dict = field(default_factory=dict)  # gekürzte Rohantwort ohne Etikett-Binärdaten


@dataclass
class Ereignis:
    zeitpunkt: datetime
    status: str
    code: str = ""
    text: str = ""
    ort: str = ""


def adresse_pruefen(a):
    """Formale Prüfung vor dem Aufruf des Dienstleisters → ``AdresseUngueltig`` mit allen Mängeln."""
    fehler = []
    if not (a.name or "").strip():
        fehler.append("Empfängername fehlt")
    if not (a.strasse or "").strip():
        fehler.append("Straße fehlt")
    elif not a.strasse_hausnummer()[1] and a.land == "DE":
        fehler.append("Hausnummer fehlt")
    if not (a.ort or "").strip():
        fehler.append("Ort fehlt")
    land = (a.land or "").upper()
    if not re.fullmatch(r"[A-Z]{2}", land):
        fehler.append("Land muss ein ISO-Ländercode mit zwei Buchstaben sein")
    plz = (a.plz or "").strip()
    if not plz:
        fehler.append("PLZ fehlt")
    elif land in PLZ_MUSTER and not re.fullmatch(PLZ_MUSTER[land], plz):
        fehler.append(f"PLZ „{plz}“ ist für {land} ungültig")
    if fehler:
        raise AdresseUngueltig("Adresse ungültig: " + ", ".join(fehler) + ".")


def _timeout():
    return float(getattr(settings, "ERP_VERSAND_TIMEOUT", 15) or 15)


class BasisAdapter:
    code = ""
    STANDARD_PRODUKT = ""

    def __init__(self, dienstleister):
        self.dl = dienstleister

    def anlegen(self, auftrag):  # pragma: no cover - abstrakt
        raise NotImplementedError

    def stornieren(self, sendungsnummer):  # pragma: no cover - abstrakt
        raise NotImplementedError

    def verfolgen(self, sendungsnummer):  # pragma: no cover - abstrakt
        raise NotImplementedError


class MockAdapter(BasisAdapter):
    """Sandbox ohne Verbindung. Sendungsnummer deterministisch aus Dienstleister und Referenz (+ Zähler).

    Sendungsverfolgung (simuliert nach Alter der Sendung): angekündigt → nach 1 h unterwegs → nach 24 h zugestellt."""
    code = "MOCK"
    PRAEFIX = {"DHL": "0034", "DPD": "0981", "UPS": "1Z", "GLS": "GLS"}

    def anlegen(self, auftrag):
        adresse_pruefen(auftrag.empfaenger)
        basis = f"{self.dl.code}|{auftrag.referenz}|{timezone.now().isoformat()}"
        ziffern = str(int(hashlib.sha256(basis.encode()).hexdigest(), 16))[:14]
        nummer = f"{self.PRAEFIX.get(self.dl.code.upper(), 'MK')}{ziffern}"
        pakete = [nummer if i == 0 else f"{nummer}{i:02d}" for i in range(len(auftrag.pakete))]
        return Ergebnis(nummer, pakete, None, auftrag.etikett_format, {"mock": True, "pakete": len(pakete)})

    def stornieren(self, sendungsnummer):
        return True

    def verfolgen(self, sendungsnummer, angelegt=None):
        angelegt = angelegt or timezone.now()
        alter = timezone.now() - angelegt
        ereignisse = [Ereignis(angelegt, Trackingereignis.Status.ANGEKUENDIGT, "MOCK-1",
                               "Sendungsdaten elektronisch übermittelt (Mock)")]
        if alter >= timedelta(hours=1):
            ereignisse.append(Ereignis(angelegt + timedelta(hours=1), Trackingereignis.Status.UNTERWEGS, "MOCK-2",
                                       "Sendung im Start-Paketzentrum bearbeitet (Mock)", "Paketzentrum"))
        if alter >= timedelta(hours=24):
            ereignisse.append(Ereignis(angelegt + timedelta(hours=24), Trackingereignis.Status.ZUGESTELLT, "MOCK-3",
                                       "Sendung zugestellt (Mock)"))
        return ereignisse


class HttpAdapter(BasisAdapter):
    SANDBOX_URL = ""
    PRODUKTIV_URL = ""

    @property
    def basis(self):
        return (self.dl.api_url or (self.SANDBOX_URL if self.dl.sandbox else self.PRODUKTIV_URL)).rstrip("/")

    def _anfrage(self, methode, pfad, *, json=None, headers=None, auth=None, data=None, params=None):
        """HTTP-Aufruf mit Timeout. → (status, json|text). Netzwerkfehler werden in Fachfehler übersetzt."""
        import requests

        url = pfad if pfad.startswith("http") else self.basis + pfad
        try:
            r = requests.request(methode, url, json=json, data=data, params=params, headers=headers or {},
                                 auth=auth, timeout=_timeout())
        except requests.Timeout as exc:
            raise Zeitueberschreitung(f"{self.dl.name}: keine Antwort innerhalb von {_timeout():g} s – bitte "
                                      f"später erneut versuchen.") from exc
        except requests.RequestException as exc:
            raise DienstleisterFehler(f"{self.dl.name}: Verbindung fehlgeschlagen ({exc.__class__.__name__}).") from exc
        try:
            inhalt = r.json()
        except ValueError:
            inhalt = {"text": (r.text or "")[:500]}
        if r.status_code in (401, 403):
            raise DienstleisterFehler(f"{self.dl.name}: Anmeldung abgelehnt (HTTP {r.status_code}) – Zugangsdaten "
                                      f"prüfen.")
        if r.status_code >= 400:
            text = self._fehlertext(inhalt) or f"HTTP {r.status_code}"
            if r.status_code in (400, 422) and self._ist_adressfehler(text):
                raise AdresseUngueltig(f"Adresse vom Dienstleister abgelehnt ({self.dl.name}): {text}")
            raise DienstleisterFehler(f"{self.dl.name}: Fehler HTTP {r.status_code}: {text}")
        return r.status_code, inhalt

    @staticmethod
    def _ist_adressfehler(text):
        t = text.lower()
        return any(w in t for w in ("address", "adress", "postal", "postleitzahl", "plz", "zip", "city",
                                    "street", "straße", "strasse", "consignee", "receiver", "ort "))

    @staticmethod
    def _fehlertext(inhalt):
        if not isinstance(inhalt, dict):
            return str(inhalt)[:300]
        teile = []
        for schluessel in ("detail", "title", "message", "text", "errorMessage"):
            if isinstance(inhalt.get(schluessel), str):
                teile.append(inhalt[schluessel])
        for item in inhalt.get("items", []) or []:
            for meldung in (item.get("validationMessages") or []):
                teile.append(f"{meldung.get('property', '')}: {meldung.get('validationMessage', '')}".strip(": "))
        resp = inhalt.get("response") or {}
        for e in (resp.get("errors") or []) if isinstance(resp, dict) else []:
            teile.append(str(e.get("message", "")))
        for e in inhalt.get("errors", []) or []:
            if isinstance(e, dict):
                teile.append(str(e.get("message") or e.get("errorMessage") or e))
        return "; ".join(t for t in teile if t)[:300]

    @staticmethod
    def _gewicht(pakete):
        return sum((Decimal(str(p.gewicht_kg)) for p in pakete), Decimal("0"))


class DHLAdapter(HttpAdapter):
    """DHL Parcel DE Shipping API v2 (``/orders``) und Sendungsverfolgung (DHL Shipment Tracking – Unified)."""
    code = "DHL"
    SANDBOX_URL = "https://api-sandbox.dhl.com/parcel/de/shipping/v2"
    PRODUKTIV_URL = "https://api-eu.dhl.com/parcel/de/shipping/v2"
    TRACKING_URL = "https://api-eu.dhl.com/track/shipments"
    STANDARD_PRODUKT = "V01PAK"

    def _kopf(self):
        return {"dhl-api-key": self.dl.zugang("api_schluessel"), "Accept-Language": "de-DE",
                "Content-Type": "application/json"}

    def _auth(self):
        return (self.dl.zugang("benutzername"), self.dl.zugang("passwort"))

    @staticmethod
    def _adresse(a, name_feld="name1"):
        strasse, nr = a.strasse_hausnummer()
        d = {name_feld: a.name[:50], "addressStreet": strasse[:50], "addressHouse": nr[:10],
             "postalCode": a.plz, "city": a.ort[:40], "country": ISO3.get(a.land.upper(), a.land.upper())}
        if a.zusatz:
            d["additionalAddressInformation1"] = a.zusatz[:60]
        if a.email:
            d["email"] = a.email
        if a.telefon:
            d["phone"] = a.telefon
        return d

    def anlegen(self, auftrag):
        sendungen = [{
            "product": auftrag.produkt or self.STANDARD_PRODUKT, "billingNumber": self.dl.zugang("abrechnungsnummer"),
            "refNo": (auftrag.referenz or "")[:35].ljust(8, "-"),
            "shipper": self._adresse(auftrag.absender), "consignee": self._adresse(auftrag.empfaenger),
            "details": {"weight": {"uom": "kg", "value": float(p.gewicht_kg)},
                        **({"dim": {"uom": "cm", "length": p.laenge_cm, "width": p.breite_cm,
                                    "height": p.hoehe_cm}} if p.laenge_cm and p.breite_cm and p.hoehe_cm else {})},
        } for p in auftrag.pakete]  # DHL: je Packstück eine Sendung (Mehrpaket ist produktabhängig)
        fmt = "ZPL2" if auftrag.etikett_format == "ZPL" else "PDF"
        _, antwort = self._anfrage("POST", "/orders", json={"profile": "STANDARD_GRUPPENPROFIL",
                                                           "shipments": sendungen},
                                   params={"includeDocs": "include", "docFormat": fmt, "printFormat": "910-300-400"},
                                   headers=self._kopf(), auth=self._auth())
        items = antwort.get("items") or []
        if not items or not all(i.get("shipmentNo") for i in items):
            raise DienstleisterFehler(f"DHL: Antwort ohne Sendungsnummer ({self._fehlertext(antwort) or 'leer'}).")
        nummern = [i["shipmentNo"] for i in items]
        etiketten = []
        for i in items:
            label = i.get("label") or {}
            if label.get("b64"):
                etiketten.append(base64.b64decode(label["b64"]))
        etikett = etiketten[0] if len(etiketten) == 1 else (_pdf_zusammen(etiketten) if fmt == "PDF" and etiketten
                                                              else b"".join(etiketten) or None)
        return Ergebnis(nummern[0], nummern, etikett, auftrag.etikett_format,
                        {"status": (antwort.get("status") or {}).get("title", ""), "sendungen": nummern})

    def stornieren(self, sendungsnummer):
        self._anfrage("DELETE", "/orders", params={"profile": "STANDARD_GRUPPENPROFIL", "shipment": sendungsnummer},
                      headers=self._kopf(), auth=self._auth())
        return True

    def verfolgen(self, sendungsnummer, angelegt=None):
        _, antwort = self._anfrage("GET", self.TRACKING_URL, params={"trackingNumber": sendungsnummer,
                                                                     "language": "de"},
                                   headers={"DHL-API-Key": self.dl.zugang("api_schluessel")})
        ereignisse = []
        for s in antwort.get("shipments") or []:
            for e in s.get("events") or []:
                ereignisse.append(Ereignis(_zeit(e.get("timestamp")), _status_dhl(e.get("statusCode", "")),
                                           str(e.get("statusCode", ""))[:40], str(e.get("description") or
                                                                                  e.get("status") or "")[:300],
                                           str(((e.get("location") or {}).get("address") or {}).get(
                                               "addressLocality", ""))[:100]))
        return ereignisse


class DPDAdapter(HttpAdapter):
    """DPD Cloud Webservice (``setOrder``, ``CancelOrder``, ``ParcelLifeCycle``)."""
    code = "DPD"
    SANDBOX_URL = "https://cloud-stage.dpd.com/api/v1"
    PRODUKTIV_URL = "https://cloud.dpd.com/api/v1"
    STANDARD_PRODUKT = "Classic"

    def _kopf(self):
        return {"Version": "100", "Language": "de_DE", "PartnerCredentials-Name": "DPD Cloud Service Alpha2",
                "PartnerCredentials-Token": self.dl.zugang("api_schluessel"),
                "UserCredentials-cloudUserID": self.dl.zugang("benutzername"),
                "UserCredentials-Token": self.dl.zugang("api_geheimnis"), "Content-Type": "application/json"}

    def anlegen(self, auftrag):
        e = auftrag.empfaenger
        strasse, nr = e.strasse_hausnummer()
        auftraege = [{"ShipAddress": {"Company": e.name[:35], "Street": strasse[:35], "HouseNo": nr[:8],
                                      "ZipCode": e.plz, "City": e.ort[:35], "Country": e.land.upper(),
                                      "Mail": e.email, "Phone": e.telefon},
                      "ParcelData": {"YourInternalID": auftrag.referenz[:35], "Content": auftrag.referenz[:35],
                                     "Weight": float(p.gewicht_kg), "Reference1": auftrag.referenz[:35],
                                     "ShipService": auftrag.produkt or self.STANDARD_PRODUKT}}
                     for p in auftrag.pakete]
        _, antwort = self._anfrage("POST", "/setOrder", headers=self._kopf(), json={
            "OrderAction": "startOrder", "OrderSettings": {
                "ShipDate": timezone.localdate().isoformat(), "LabelSize": "PDF_A6", "LabelStartPosition":
                "UpperLeft"}, "OrderDataList": auftraege})
        if antwort.get("ErrorDataList"):
            text = "; ".join(str(x.get("ErrorMsgLong") or x.get("ErrorMsgShort") or x) for x in antwort["ErrorDataList"])
            if self._ist_adressfehler(text):
                raise AdresseUngueltig(f"Adresse vom Dienstleister abgelehnt (DPD): {text[:300]}")
            raise DienstleisterFehler(f"DPD: {text[:300]}")
        label = antwort.get("LabelResponse") or {}
        nummern = [x.get("ParcelNo") for x in (label.get("LabelDataList") or []) if x.get("ParcelNo")]
        if not nummern:
            raise DienstleisterFehler("DPD: Antwort ohne Paketnummer.")
        pdf = base64.b64decode(label["LabelPDF"]) if label.get("LabelPDF") else None
        return Ergebnis(nummern[0], nummern, pdf, "PDF", {"pakete": nummern})

    def stornieren(self, sendungsnummer):
        _, antwort = self._anfrage("POST", "/setOrder", headers=self._kopf(), json={
            "OrderAction": "cancelOrder", "ParcelNo": sendungsnummer})
        if antwort.get("ErrorDataList"):
            raise DienstleisterFehler(f"DPD: Storno abgelehnt ({antwort['ErrorDataList'][0]}).")
        return True

    def verfolgen(self, sendungsnummer, angelegt=None):
        _, antwort = self._anfrage("GET", f"/ParcelLifeCycle/{sendungsnummer}", headers=self._kopf())
        ereignisse = []
        for e in ((antwort.get("ParcelLifeCycleData") or {}).get("scanInfo") or []):
            code = str(e.get("ScanCode") or e.get("status") or "")
            ereignisse.append(Ereignis(_zeit(e.get("Date") or e.get("date")), _status_text(code, e.get("Text", "")),
                                       code[:40], str(e.get("Text") or "")[:300], str(e.get("Location") or "")[:100]))
        return ereignisse


class UPSAdapter(HttpAdapter):
    """UPS Shipping API (``/api/shipments/v2409/ship``), Void und Tracking (``/api/track/v1/details``)."""
    code = "UPS"
    SANDBOX_URL = "https://wwwcie.ups.com"
    PRODUKTIV_URL = "https://onlinetools.ups.com"
    STANDARD_PRODUKT = "11"  # UPS Standard

    def _token(self):
        _, antwort = self._anfrage("POST", "/security/v1/oauth/token", data={"grant_type": "client_credentials"},
                                   auth=(self.dl.zugang("api_schluessel"), self.dl.zugang("api_geheimnis")),
                                   headers={"Content-Type": "application/x-www-form-urlencoded"})
        token = antwort.get("access_token")
        if not token:
            raise DienstleisterFehler("UPS: kein Zugriffstoken erhalten – Client-ID/Secret prüfen.")
        return {"Authorization": f"Bearer {token}", "transId": "pyron-erp", "transactionSrc": "pyron-erp"}

    @staticmethod
    def _adresse(a):
        return {"Name": a.name[:35], "AttentionName": (a.zusatz or a.name)[:35],
                "Phone": {"Number": a.telefon or "0"},
                "Address": {"AddressLine": [a.strasse[:35]], "City": a.ort[:30], "PostalCode": a.plz,
                            "CountryCode": a.land.upper()}}

    def anlegen(self, auftrag):
        kopf = self._token()
        absender = self._adresse(auftrag.absender) | {"ShipperNumber": self.dl.zugang("kundennummer")}
        pakete = [{"Packaging": {"Code": "02"}, "PackageWeight": {"UnitOfMeasurement": {"Code": "KGS"},
                                                                   "Weight": f"{p.gewicht_kg:.1f}"}}
                  for p in auftrag.pakete]
        fmt = "ZPL" if auftrag.etikett_format == "ZPL" else "GIF"
        _, antwort = self._anfrage("POST", "/api/shipments/v2409/ship", headers=kopf, json={"ShipmentRequest": {
            "Shipment": {"Description": auftrag.referenz[:35], "Shipper": absender,
                         "ShipTo": self._adresse(auftrag.empfaenger), "ShipFrom": self._adresse(auftrag.absender),
                         "PaymentInformation": {"ShipmentCharge": {"Type": "01", "BillShipper": {
                             "AccountNumber": self.dl.zugang("kundennummer")}}},
                         "Service": {"Code": auftrag.produkt or self.STANDARD_PRODUKT}, "Package": pakete,
                         "ReferenceNumber": {"Value": auftrag.referenz[:35]}},
            "LabelSpecification": {"LabelImageFormat": {"Code": fmt}, "LabelStockSize": {"Height": "6", "Width": "4"}}}})
        ergebnis = ((antwort.get("ShipmentResponse") or {}).get("ShipmentResults") or {})
        nummer = ergebnis.get("ShipmentIdentificationNumber")
        if not nummer:
            raise DienstleisterFehler("UPS: Antwort ohne Sendungsnummer.")
        pkgs = ergebnis.get("PackageResults") or []
        pkgs = pkgs if isinstance(pkgs, list) else [pkgs]
        nummern = [p.get("TrackingNumber") for p in pkgs if p.get("TrackingNumber")] or [nummer]
        bilder = [base64.b64decode(p["ShippingLabel"]["GraphicImage"]) for p in pkgs
                  if (p.get("ShippingLabel") or {}).get("GraphicImage")]
        if fmt == "ZPL":
            etikett, fmt_erg = (b"".join(bilder) or None), "ZPL"
        else:
            etikett, fmt_erg = (_bilder_als_pdf(bilder) if bilder else None), "PDF"
        return Ergebnis(nummer, nummern, etikett, fmt_erg, {"pakete": nummern})

    def stornieren(self, sendungsnummer):
        self._anfrage("DELETE", f"/api/shipments/v2409/void/cancel/{sendungsnummer}", headers=self._token())
        return True

    def verfolgen(self, sendungsnummer, angelegt=None):
        _, antwort = self._anfrage("GET", f"/api/track/v1/details/{sendungsnummer}", headers=self._token(),
                                   params={"locale": "de_DE"})
        ereignisse = []
        for s in ((antwort.get("trackResponse") or {}).get("shipment") or []):
            for p in s.get("package") or []:
                for a in p.get("activity") or []:
                    st = a.get("status") or {}
                    zeit = _zeit(f"{a.get('date', '')}{a.get('time', '')}", "%Y%m%d%H%M%S")
                    ort = ((a.get("location") or {}).get("address") or {}).get("city", "")
                    ereignisse.append(Ereignis(zeit, _status_ups(st.get("type", "")), str(st.get("code", ""))[:40],
                                               str(st.get("description", ""))[:300], str(ort)[:100]))
        return ereignisse


class GLSAdapter(HttpAdapter):
    """GLS ShipIT (``/backend/rs/shipments``, ``/shipments/cancel/{TrackID}``, ``/tracking/parceldetails``)."""
    code = "GLS"
    SANDBOX_URL = "https://shipit-wbm-test01.gls-group.eu:8443"
    PRODUKTIV_URL = "https://shipit-wbm-de01.gls-group.eu:443"
    STANDARD_PRODUKT = "PARCEL"

    def _auth(self):
        return (self.dl.zugang("benutzername"), self.dl.zugang("passwort"))

    KOPF = {"Accept": "application/glsVersion1+json, application/json",
            "Content-Type": "application/glsVersion1+json"}

    def anlegen(self, auftrag):
        e = auftrag.empfaenger
        strasse, nr = e.strasse_hausnummer()
        _, antwort = self._anfrage("POST", "/backend/rs/shipments", auth=self._auth(), headers=self.KOPF, json={
            "Shipment": {"ShipmentReference": [auftrag.referenz[:40]], "Product": auftrag.produkt or
                         self.STANDARD_PRODUKT,
                         "Consignee": {"Address": {"Name1": e.name[:40], "Name2": e.zusatz[:40],
                                                   "CountryCode": e.land.upper(), "ZIPCode": e.plz,
                                                   "City": e.ort[:40], "Street": strasse[:40], "StreetNumber": nr,
                                                   "eMail": e.email, "MobilePhoneNumber": e.telefon}},
                         "Shipper": {"ContactID": self.dl.zugang("kundennummer")},
                         "ShipmentUnit": [{"Weight": float(p.gewicht_kg)} for p in auftrag.pakete]},
            "PrintingOptions": {"ReturnLabels": {"TemplateSet": "NONE", "LabelFormat":
                                                 "ZEBRA" if auftrag.etikett_format == "ZPL" else "PDF"}}})
        daten = antwort.get("CreatedShipment") or {}
        einheiten = [u for u in (daten.get("ParcelData") or []) if u.get("TrackID")]
        if not einheiten:
            raise DienstleisterFehler("GLS: Antwort ohne TrackID.")
        nummern = [u["TrackID"] for u in einheiten]
        etiketten = [base64.b64decode(x) for x in (daten.get("PrintData") or [{}])[0].get("Data", "").split(",") if x] \
            if daten.get("PrintData") else []
        etikett = etiketten[0] if etiketten else None
        return Ergebnis(nummern[0], nummern, etikett, auftrag.etikett_format, {"pakete": nummern})

    def stornieren(self, sendungsnummer):
        _, antwort = self._anfrage("POST", f"/backend/rs/shipments/cancel/{sendungsnummer}", auth=self._auth(),
                                   headers=self.KOPF)
        if str(antwort.get("result", "CANCELLED")).upper() not in ("CANCELLED", "CANCELLATION_PENDING"):
            raise DienstleisterFehler(f"GLS: Storno abgelehnt ({antwort.get('result')}).")
        return True

    def verfolgen(self, sendungsnummer, angelegt=None):
        _, antwort = self._anfrage("POST", "/backend/rs/tracking/parceldetails", auth=self._auth(),
                                   headers=self.KOPF, json={"TrackID": sendungsnummer})
        ereignisse = []
        for h in ((antwort.get("UnitDetail") or {}).get("History") or []):
            code = str(h.get("StatusCode") or "")
            ereignisse.append(Ereignis(_zeit(h.get("Date")), _status_text(code, h.get("Description", "")),
                                       code[:40], str(h.get("Description") or "")[:300],
                                       str((h.get("Location") or {}).get("Name", "") if isinstance(
                                           h.get("Location"), dict) else h.get("Location") or "")[:100]))
        return ereignisse


ADAPTER = {"MOCK": MockAdapter, "DHL": DHLAdapter, "DPD": DPDAdapter, "UPS": UPSAdapter, "GLS": GLSAdapter}


def adapter_fuer(dienstleister):
    """Adapter des Dienstleisters. ``ERP_VERSAND_ADAPTER=mock`` erzwingt global den Mock (Test-/Schulungssystem)."""
    erzwungen = str(getattr(settings, "ERP_VERSAND_ADAPTER", "auto") or "auto").strip().lower()
    if erzwungen == "mock" or dienstleister.adapter == Versanddienstleister.Adapter.MOCK:
        return MockAdapter(dienstleister)
    if not dienstleister.zugang_vollstaendig:
        raise DienstleisterFehler(f"{dienstleister.name}: Zugangsdaten unvollständig – bitte unter Paketversand → "
                                  f"Dienstleister oder per Umgebungsvariable ERP_VERSAND_{dienstleister.code}_… "
                                  f"hinterlegen.")
    return ADAPTER[dienstleister.adapter](dienstleister)


# ------------------------------------------------------------------ Hilfsfunktionen

def _zeit(wert, fmt=None):
    if not wert:
        return timezone.now()
    try:
        if fmt:
            zeit = datetime.strptime(str(wert), fmt)
        else:
            zeit = datetime.fromisoformat(str(wert).replace("Z", "+00:00"))
    except ValueError:
        return timezone.now()
    return timezone.make_aware(zeit) if timezone.is_naive(zeit) else zeit


def _status_text(code, text=""):
    t = f"{code} {text}".lower()
    if any(w in t for w in ("deliver", "zugestellt", "zustellung erfolgt")) and "out for" not in t:
        return Trackingereignis.Status.ZUGESTELLT
    if any(w in t for w in ("out for delivery", "in zustellung", "zustellfahrzeug")):
        return Trackingereignis.Status.ZUSTELLUNG
    if any(w in t for w in ("return", "rücklauf", "retoure")):
        return Trackingereignis.Status.RUECKLAUF
    if any(w in t for w in ("problem", "exception", "nicht zustellbar", "fehl", "damage")):
        return Trackingereignis.Status.PROBLEM
    if any(w in t for w in ("pre-transit", "angekündigt", "daten übermittelt", "information received")):
        return Trackingereignis.Status.ANGEKUENDIGT
    return Trackingereignis.Status.UNTERWEGS


def _status_dhl(code):
    return {"pre-transit": Trackingereignis.Status.ANGEKUENDIGT, "transit": Trackingereignis.Status.UNTERWEGS,
            "delivered": Trackingereignis.Status.ZUGESTELLT, "failure": Trackingereignis.Status.PROBLEM,
            "unknown": Trackingereignis.Status.UNTERWEGS}.get(str(code).lower(), _status_text(code))


def _status_ups(typ):
    return {"M": Trackingereignis.Status.ANGEKUENDIGT, "P": Trackingereignis.Status.UNTERWEGS,
            "I": Trackingereignis.Status.UNTERWEGS, "O": Trackingereignis.Status.ZUSTELLUNG,
            "D": Trackingereignis.Status.ZUGESTELLT, "X": Trackingereignis.Status.PROBLEM,
            "RS": Trackingereignis.Status.RUECKLAUF}.get(str(typ).upper(), Trackingereignis.Status.UNTERWEGS)


def _pdf_zusammen(teile):
    import io

    from pypdf import PdfReader, PdfWriter

    w = PdfWriter()
    for t in teile:
        for seite in PdfReader(io.BytesIO(t)).pages:
            w.add_page(seite)
    puffer = io.BytesIO()
    w.write(puffer)
    return puffer.getvalue()


def _bilder_als_pdf(bilder):
    """UPS liefert GIF-Etiketten → ein PDF mit einer Seite je Packstück (Pillow, hochkant)."""
    import io

    from PIL import Image

    seiten = []
    for b in bilder:
        bild = Image.open(io.BytesIO(b)).convert("RGB")
        seiten.append(bild.rotate(90, expand=True) if bild.width > bild.height else bild)
    puffer = io.BytesIO()
    seiten[0].save(puffer, "PDF", save_all=True, append_images=seiten[1:], resolution=203.0)
    return puffer.getvalue()
