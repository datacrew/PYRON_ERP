"""Tests Paketversand (P5 Feature E1). Alle Dienstleister-Schnittstellen sind vollständig gemockt – es findet kein
Netzwerkzugriff statt (``requests.request`` wird ersetzt, der Mock-Adapter arbeitet ohne Verbindung)."""
import base64
import io
import os
import tempfile
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest import mock

import requests
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.forms.models import model_to_dict
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.stammdaten.models import Artikel, Geschaeftspartner
from apps.vertrieb import services as VS

from . import adapter as A
from . import services as S
from .models import (AdresseUngueltig, DienstleisterFehler, Packstueck, PaketversandFehler, Sendung,
                     Trackingereignis, Versanddienstleister, Versandprotokoll, Zeitueberschreitung)

D = Decimal
St = Sendung.Status
P = Versandprotokoll.Aktion
API = "/api/v1/paketversand"


def _pdf(seiten=1):
    from pypdf import PdfWriter

    w = PdfWriter()
    for _ in range(seiten):
        w.add_blank_page(width=283, height=425)
    puffer = io.BytesIO()
    w.write(puffer)
    return puffer.getvalue()


def _gif():
    from PIL import Image

    puffer = io.BytesIO()
    Image.new("RGB", (400, 600), "white").save(puffer, "GIF")
    return puffer.getvalue()


def _antwort(status=200, daten=None, text=""):
    r = mock.Mock(status_code=status, text=text)
    if daten is None:
        r.json.side_effect = ValueError("kein JSON")
    else:
        r.json.return_value = daten
    return r


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        User = get_user_model()
        cls.admin = User.objects.get(username="admin")
        cls.vt = User.objects.get(username="vertrieb")
        cls.lg = User.objects.get(username="lager")
        cls.gast = User.objects.get(username="gast")
        cls.leitung = User.objects.get(username="leitung")
        cls.buha = User.objects.get(username="buchhaltung")
        cls.mueller = Geschaeftspartner.objects.get(name="Müller Maschinenbau GmbH")
        cls.f5000 = Artikel.objects.get(artikelnummer="F-5000")
        cls.dhl = Versanddienstleister.objects.get(code="DHL")
        cls.dpd = Versanddienstleister.objects.get(code="DPD")
        cls.ups = Versanddienstleister.objects.get(code="UPS")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        einstellungen = override_settings(MEDIA_ROOT=tmp.name, ERP_VERSAND_ADAPTER="auto", ERP_VERSAND_TIMEOUT=5)
        einstellungen.enable()
        self.addCleanup(einstellungen.disable)
        # Schutz: ohne ausdrücklichen Mock im Test darf kein Dienstleister im Netz erreicht werden
        netz = mock.patch("requests.request", side_effect=AssertionError("Netzwerkzugriff im Test"))
        netz.start()
        self.addCleanup(netz.stop)

    def lieferung(self, menge=2, buchen=True):
        a = VS.auftrag_bestaetigen(VS.auftrag_anlegen(self.mueller, [{"artikel": self.f5000, "menge": menge}],
                                                      self.vt), self.vt)
        lf = VS.lieferung_anlegen(a, benutzer=self.lg)
        return VS.warenausgang_buchen(lf, self.lg) if buchen else lf

    def sendung(self, lf=None, dl=None, pakete=None, **kw):
        return S.sendung_anlegen(lf or self.lieferung(), dl or self.dhl,
                                 pakete or [{"gewicht_kg": "2.5"}, {"gewicht_kg": "1,2", "laenge_cm": 40,
                                                                     "breite_cm": 30, "hoehe_cm": 20}],
                                 self.lg, **kw)

    def http_dienstleister(self, dl, adapter):
        dl.adapter = adapter
        dl.benutzername, dl.passwort = "pyron-user", "geheim-Passwort-1"
        dl.api_schluessel, dl.api_geheimnis = "schluessel-123", "geheimnis-456"
        dl.kundennummer, dl.abrechnungsnummer = "A1B2C3", "33333333330101"
        dl.save()
        return dl


# ---------------------------------------------------------------- Ablauf mit Mock-Adapter

class AblaufTests(Basis):
    def test_anlage_etikett_packstuecke_protokoll_storno(self):
        lf = self.lieferung()
        vorher_lf = model_to_dict(lf)
        vorher_beleg = model_to_dict(lf.beleg)
        s = self.sendung(lf)
        self.assertTrue(s.nummer.startswith("SEND-"))
        self.assertEqual((s.status, s.adapter, s.sandbox), (St.ANGELEGT, "MOCK", True))
        self.assertTrue(s.sendungsnummer.startswith("0034"))
        self.assertEqual(s.referenz, lf.beleg.nummer)
        self.assertEqual(s.empfaenger_name, lf.name)
        self.assertEqual(s.gewicht_kg, D("3.700"))
        pakete = list(s.packstuecke.order_by("lfd_nr"))
        self.assertEqual([p.lfd_nr for p in pakete], [1, 2])
        self.assertEqual(pakete[0].paketnummer, s.sendungsnummer)
        self.assertEqual(pakete[1].masse, "40 × 30 × 20 cm")
        # Versandetikett über die A2-Vorlage (ein Etikett je Packstück), Prüfsumme gespeichert
        self.assertEqual(s.etikett_quelle, "A2-Vorlage")
        daten = S.etikett_lesen(s)
        self.assertTrue(daten.startswith(b"%PDF"))
        self.assertEqual(S.sha256(daten), s.etikett_sha256)
        from pypdf import PdfReader
        self.assertEqual(len(PdfReader(io.BytesIO(daten)).pages), 2)
        from apps.etiketten.models import Etikettendruck
        self.assertTrue(Etikettendruck.objects.filter(vorlage__kontext="VERSAND").exists())
        aktionen = list(s.protokoll.order_by("pk").values_list("aktion", flat=True))
        self.assertEqual(aktionen, [P.ANGELEGT, P.ETIKETT])
        etikett_eintrag = s.protokoll.get(aktion=P.ETIKETT)
        self.assertEqual((etikett_eintrag.pruefsumme, etikett_eintrag.sendungsnummer),
                         (s.etikett_sha256, s.sendungsnummer))
        # zweite aktive Sendung zum selben Lieferschein ist nicht möglich
        with self.assertRaisesMessage(PaketversandFehler, "bereits die Sendung"):
            self.sendung(lf)
        # Storno nur mit Grund; danach ist eine neue Sendung möglich
        with self.assertRaisesMessage(PaketversandFehler, "Stornogrund"):
            S.stornieren(s, self.lg, " ")
        s = S.stornieren(s, self.lg, "Falsches Gewicht")
        self.assertEqual(s.status, St.STORNIERT)
        self.assertIsNotNone(s.storniert_am)
        with self.assertRaisesMessage(PaketversandFehler, "storniert"):
            S.etikett_drucken(s, self.lg)
        with self.assertRaisesMessage(PaketversandFehler, "ist „Storniert"):
            S.stornieren(s, self.lg, "nochmal")
        neu = self.sendung(lf, self.dpd, [{"gewicht_kg": 5}])
        self.assertNotEqual(neu.sendungsnummer, s.sendungsnummer)
        # GoBD: der Lieferschein und sein Beleg bleiben unverändert
        lf.refresh_from_db()
        lf.beleg.refresh_from_db()
        self.assertEqual(model_to_dict(lf), vorher_lf)
        self.assertEqual(model_to_dict(lf.beleg), vorher_beleg)
        self.assertEqual(Versandprotokoll.objects.filter(lieferung=lf, aktion=P.STORNIERT).count(), 1)

    def test_vorbedingungen_und_pruefungen(self):
        lf = self.lieferung(buchen=False)
        with self.assertRaisesMessage(PaketversandFehler, "erst ab „Kommissioniert"):
            self.sendung(lf)
        lf = self.lieferung()
        for pakete, meldung in (([], "Mindestens ein Packstück"), ([{"gewicht_kg": "0"}], "größer als 0"),
                                ([{"gewicht_kg": "40"}], "Höchstgewicht"), ([{"gewicht_kg": "abc"}], "keine Zahl"),
                                ([{"gewicht_kg": "1", "laenge_cm": "500"}], "zwischen 1 und 400"),
                                ([{"gewicht_kg": "1"}] * 100, "Höchstens 99")):
            with self.subTest(meldung), self.assertRaisesMessage(PaketversandFehler, meldung):
                S.sendung_anlegen(lf, self.dhl, pakete, self.lg)
        with self.assertRaisesMessage(PaketversandFehler, "Unbekanntes Etikettformat"):
            self.sendung(lf, etikett_format="PNG")
        self.dhl.aktiv = False
        self.dhl.save()
        with self.assertRaisesMessage(PaketversandFehler, "deaktiviert"):
            self.sendung(lf)
        self.assertFalse(Sendung.objects.exists())

    def test_vorschlag_verteilt_nach_hoechstgewicht(self):
        lf = self.lieferung()
        with mock.patch.object(type(lf), "gewicht", new_callable=mock.PropertyMock, return_value=D("70")):
            v = S.vorschlag(lf, self.dhl)
        self.assertEqual(len(v["pakete"]), 3)
        self.assertTrue(all(p["gewicht_kg"] <= self.dhl.max_gewicht_kg for p in v["pakete"]))
        self.assertEqual(v["empfaenger"]["plz"], lf.plz)

    def test_zpl_etikett(self):
        s = self.sendung(etikett_format="ZPL")
        self.assertEqual(s.etikett_format, "ZPL")
        self.assertTrue(S.etikett_lesen(s).lstrip().startswith(b"^XA"))
        self.assertTrue(s.etikett_dateiname.endswith(".zpl"))

    def test_veraenderte_etikettdatei_wird_erkannt(self):
        s = self.sendung()
        with open(s.etikett.path, "ab") as f:
            f.write(b"manipuliert")
        with self.assertRaisesMessage(PaketversandFehler, "Prüfsumme"):
            S.etikett_lesen(s)

    def test_verfolgung_mock_und_statusableitung(self):
        ad = A.MockAdapter(self.dhl)
        jetzt = timezone.now()
        self.assertEqual(len(ad.verfolgen("X", angelegt=jetzt)), 1)
        self.assertEqual(ad.verfolgen("X", angelegt=jetzt - timedelta(hours=2))[-1].status, "UNTERWEGS")
        self.assertEqual(ad.verfolgen("X", angelegt=jetzt - timedelta(hours=25))[-1].status, "ZUGESTELLT")
        s = self.sendung()
        s, neue = S.verfolgen(s, self.lg)
        self.assertEqual((len(neue), s.status), (1, St.ANGELEGT))
        self.assertIsNotNone(s.tracking_aktualisiert)
        basis = s.erstellt_am
        ereignisse = [A.Ereignis(basis + timedelta(minutes=5), Trackingereignis.Status.ANGEKUENDIGT, "1"),
                      A.Ereignis(basis + timedelta(hours=2), Trackingereignis.Status.UNTERWEGS, "2", "Paketzentrum"),
                      A.Ereignis(basis + timedelta(hours=9), Trackingereignis.Status.ZUGESTELLT, "3", "Zugestellt")]
        with mock.patch.object(A.MockAdapter, "verfolgen", return_value=ereignisse):
            s, neue = S.verfolgen(s, self.lg)
            self.assertEqual((len(neue), s.status), (3, St.ZUGESTELLT))
            self.assertEqual(s.zugestellt_am, ereignisse[-1].zeitpunkt)
            s, neue = S.verfolgen(s, self.lg)  # keine doppelten Ereignisse
            self.assertEqual(len(neue), 0)
        self.assertEqual(s.ereignisse.count(), 4)
        self.assertEqual(s.protokoll.filter(aktion=P.TRACKING).count(), 2)
        with self.assertRaisesMessage(PaketversandFehler, "nur vor der Übergabe"):
            S.stornieren(s, self.lg, "zu spät")

    def test_verfolgen_alle_und_kommando(self):
        self.sendung()
        self.assertEqual(S.verfolgen_alle(), (1, []))
        aus = StringIO()
        call_command("paketversand_verfolgen", "--limit", "10", stdout=aus)
        self.assertIn("1 Sendung(en) aktualisiert, 0 Fehler", aus.getvalue())

    def test_druck_ueber_a1(self):
        from apps.druck.models import Belegart, Druckauftrag, Drucker, Druckregel
        from apps.druck.tests import FakeAdapter

        s = self.sendung()
        with self.assertRaisesMessage(PaketversandFehler, "kein Standarddrucker"):
            S.etikett_drucken(s, self.lg)
        with self.assertRaisesMessage(PaketversandFehler, "druck/anlegen"):
            S.etikett_drucken(s, self.gast)
        fake = FakeAdapter()
        d = Drucker.objects.create(name="Versand-Zebra", warteschlange="Versand_Etiketten")
        Druckregel.objects.create(belegart=Belegart.ETIKETT, drucker=d)
        with override_settings(ERP_DRUCK_SOFORT="ja"), \
                mock.patch("apps.druck.adapter.adapter_holen", return_value=fake):
            auftrag = S.etikett_drucken(s, self.lg)
        self.assertEqual(len(fake.gesendet), 1)
        self.assertTrue(fake.gesendet[0]["daten"].startswith(b"%PDF"))
        auftrag = Druckauftrag.objects.get(pk=auftrag.pk)
        self.assertEqual((auftrag.quelle, auftrag.quelle_id, auftrag.belegart),
                         ("paketversand_etikett", s.pk, Belegart.ETIKETT))
        s.refresh_from_db()
        self.assertEqual(s.status, St.GEDRUCKT)
        self.assertEqual(s.protokoll.get(aktion=P.DRUCK).pruefsumme, s.etikett_sha256)
        # ZPL nur an Raw-Drucker
        zpl = self.sendung(etikett_format="ZPL")
        with self.assertRaisesMessage(PaketversandFehler, "kein Raw-/ZPL-Drucker"):
            S.etikett_drucken(zpl, self.lg, drucker=d)


# ---------------------------------------------------------------- Fehlerfälle und HTTP-Adapter (gemockt)

@override_settings(ERP_VERSAND_ADAPTER="auto")
class AdapterTests(Basis):
    def test_adresse_ungueltig_formal(self):
        lf = self.lieferung()
        with self.assertRaises(AdresseUngueltig) as ctx:
            self.sendung(lf, empfaenger={"plz": "123", "strasse": "Hauptstraße"})
        self.assertIn("PLZ „123“ ist für DE ungültig", str(ctx.exception))
        self.assertIn("Hausnummer fehlt", str(ctx.exception))
        fehler = Versandprotokoll.objects.get(aktion=P.FEHLER)
        self.assertEqual((fehler.lieferung, fehler.daten["fehlerart"]), (lf, "AdresseUngueltig"))
        self.assertFalse(Sendung.objects.exists())
        for adresse, teil in ((A.Adresse("", "Weg 1", "12345", "Ort"), "Empfängername fehlt"),
                              (A.Adresse("X", "Weg 1", "1010", "Wien", "AUT"), "ISO-Ländercode"),
                              (A.Adresse("X", "Weg 1", "", "Ort"), "PLZ fehlt")):
            with self.subTest(teil), self.assertRaisesMessage(AdresseUngueltig, teil):
                A.adresse_pruefen(adresse)
        A.adresse_pruefen(A.Adresse("X", "Rue de la Paix", "75002", "Paris", "FR"))  # Hausnummer nur für DE Pflicht

    def test_adresse_vom_dienstleister_abgelehnt(self):
        self.http_dienstleister(self.dhl, "DHL")
        antwort = _antwort(400, {"title": "Bad Request", "items": [{"validationMessages": [
            {"property": "consignee.postalCode", "validationMessage": "Invalid postal code for city"}]}]})
        with mock.patch("requests.request", return_value=antwort):
            with self.assertRaisesMessage(AdresseUngueltig, "Adresse vom Dienstleister abgelehnt (DHL"):
                self.sendung()
        self.assertEqual(Versandprotokoll.objects.get(aktion=P.FEHLER).daten["fehlerart"], "AdresseUngueltig")

    def test_zeitueberschreitung(self):
        self.http_dienstleister(self.dhl, "DHL")
        with mock.patch("requests.request", side_effect=requests.Timeout("timeout")) as req:
            with self.assertRaisesMessage(Zeitueberschreitung, "keine Antwort innerhalb von 5 s"):
                self.sendung()
        self.assertEqual(req.call_args.kwargs["timeout"], 5.0)
        self.assertEqual(Versandprotokoll.objects.get(aktion=P.FEHLER).daten["fehlerart"], "Zeitueberschreitung")
        self.assertFalse(Sendung.objects.exists())

    def test_verbindungs_und_anmeldefehler(self):
        self.http_dienstleister(self.dhl, "DHL")
        for wirkung, meldung in ((requests.ConnectionError("x"), "Verbindung fehlgeschlagen"),
                                 (_antwort(401, {"detail": "Unauthorized"}), "Anmeldung abgelehnt (HTTP 401)"),
                                 (_antwort(500, None, "Interner Fehler"), "Fehler HTTP 500"),
                                 (_antwort(200, {"items": []}), "Antwort ohne Sendungsnummer")):
            with self.subTest(meldung), mock.patch("requests.request", **(
                    {"side_effect": wirkung} if isinstance(wirkung, Exception) else {"return_value": wirkung})):
                with self.assertRaisesMessage(DienstleisterFehler, meldung):
                    self.sendung()
        texte = " ".join(Versandprotokoll.objects.values_list("text", flat=True))
        self.assertNotIn("geheim-Passwort-1", texte)

    def test_dhl_erfolg_mehrere_packstuecke_storno_tracking(self):
        self.http_dienstleister(self.dhl, "DHL")
        aufrufe = []

        def antwort(methode, url, **kw):
            aufrufe.append((methode, url, kw))
            if methode == "POST":
                return _antwort(200, {"status": {"title": "OK"}, "items": [
                    {"shipmentNo": "00340434161094042557", "label": {"b64": base64.b64encode(_pdf()).decode()}},
                    {"shipmentNo": "00340434161094042558", "label": {"b64": base64.b64encode(_pdf()).decode()}}]})
            if methode == "GET":
                return _antwort(200, {"shipments": [{"events": [
                    {"timestamp": "2026-12-10T08:00:00+01:00", "statusCode": "transit", "description": "Im Zentrum",
                     "location": {"address": {"addressLocality": "Leipzig"}}},
                    {"timestamp": "2026-12-11T10:00:00+01:00", "statusCode": "delivered",
                     "description": "Zugestellt"}]}]})
            return _antwort(200, {"status": {"title": "OK"}})

        with mock.patch("requests.request", side_effect=antwort):
            s = self.sendung()
            self.assertEqual((s.adapter, s.sendungsnummer, s.etikett_quelle),
                             ("DHL", "00340434161094042557", "Dienstleister"))
            self.assertEqual(list(s.packstuecke.values_list("paketnummer", flat=True)),
                             ["00340434161094042557", "00340434161094042558"])
            from pypdf import PdfReader
            self.assertEqual(len(PdfReader(io.BytesIO(S.etikett_lesen(s))).pages), 2)
            methode, url, kw = aufrufe[0]
            self.assertEqual(url, "https://api-sandbox.dhl.com/parcel/de/shipping/v2/orders")
            self.assertEqual(kw["auth"], ("pyron-user", "geheim-Passwort-1"))
            self.assertEqual(kw["headers"]["dhl-api-key"], "schluessel-123")
            self.assertEqual(kw["json"]["shipments"][0]["consignee"]["country"], "DEU")
            self.assertEqual(kw["json"]["shipments"][0]["billingNumber"], "33333333330101")
            s, neue = S.verfolgen(s, self.lg)
            self.assertEqual((len(neue), s.status), (2, St.ZUGESTELLT))
            self.assertEqual(s.ereignisse.get(code="transit").ort, "Leipzig")
            zweite = self.sendung()
            S.stornieren(zweite, self.lg, "doppelt")
            self.assertEqual(aufrufe[-1][0], "DELETE")
            self.assertEqual(aufrufe[-1][2]["params"]["shipment"], zweite.sendungsnummer)
        protokoll = Versandprotokoll.objects.filter(sendung=s, aktion=P.ANGELEGT).get()
        self.assertNotIn("b64", str(protokoll.daten))  # keine Etikett-Binärdaten im Protokoll

    def test_dhl_produktiv_url_und_umgebungsvariablen(self):
        self.http_dienstleister(self.dhl, "DHL")
        self.dhl.sandbox = False
        self.dhl.passwort = ""
        self.dhl.save()
        self.assertFalse(self.dhl.zugang_vollstaendig)
        with self.assertRaisesMessage(DienstleisterFehler, "Zugangsdaten unvollständig"):
            self.sendung()
        with mock.patch.dict(os.environ, {"ERP_VERSAND_DHL_PASSWORT": "aus-der-umgebung",
                                          "ERP_VERSAND_DHL_API_SCHLUESSEL": "env-key"}):
            self.assertEqual(self.dhl.zugang_quelle("passwort"), "Umgebung")
            self.assertTrue(self.dhl.zugang_vollstaendig)
            antwort = _antwort(200, {"items": [{"shipmentNo": "1", "label": {"b64": base64.b64encode(
                _pdf()).decode()}}]})
            with mock.patch("requests.request", return_value=antwort) as req:
                self.sendung()
            self.assertEqual(req.call_args.kwargs["auth"], ("pyron-user", "aus-der-umgebung"))
            self.assertEqual(req.call_args.kwargs["headers"]["dhl-api-key"], "env-key")
            self.assertTrue(req.call_args.args[1].startswith("https://api-eu.dhl.com/"))
        self.assertEqual(self.dhl.zugang_quelle("passwort"), "–")

    def test_mock_erzwungen(self):
        self.http_dienstleister(self.dhl, "DHL")
        with override_settings(ERP_VERSAND_ADAPTER="mock"), mock.patch("requests.request") as req:
            s = self.sendung()
        req.assert_not_called()
        self.assertEqual((s.adapter, s.sandbox), ("MOCK", True))

    def test_ups_token_und_gif_etikett(self):
        self.http_dienstleister(self.ups, "UPS")
        aufrufe = []

        def antwort(methode, url, **kw):
            aufrufe.append((methode, url, kw))
            if "oauth" in url:
                return _antwort(200, {"access_token": "tok-1"})
            return _antwort(200, {"ShipmentResponse": {"ShipmentResults": {
                "ShipmentIdentificationNumber": "1Z999AA10123456784",
                "PackageResults": {"TrackingNumber": "1Z999AA10123456784",
                                   "ShippingLabel": {"GraphicImage": base64.b64encode(_gif()).decode()}}}}})

        with mock.patch("requests.request", side_effect=antwort):
            s = self.sendung(dl=self.ups, pakete=[{"gewicht_kg": 3}])
        self.assertEqual(s.sendungsnummer, "1Z999AA10123456784")
        self.assertTrue(S.etikett_lesen(s).startswith(b"%PDF"))
        self.assertEqual(aufrufe[0][2]["auth"], ("schluessel-123", "geheimnis-456"))
        self.assertEqual(aufrufe[1][2]["headers"]["Authorization"], "Bearer tok-1")
        self.assertEqual(aufrufe[1][2]["json"]["ShipmentRequest"]["Shipment"]["Shipper"]["ShipperNumber"], "A1B2C3")
        with mock.patch("requests.request", return_value=_antwort(200, {})):
            with self.assertRaisesMessage(DienstleisterFehler, "kein Zugriffstoken"):
                self.sendung(dl=self.ups, pakete=[{"gewicht_kg": 3}])

    def test_dpd_erfolg_und_adressfehler(self):
        self.http_dienstleister(self.dpd, "DPD")
        ok = _antwort(200, {"LabelResponse": {"LabelPDF": base64.b64encode(_pdf()).decode(),
                                              "LabelDataList": [{"ParcelNo": "09981122334455"}]}})
        with mock.patch("requests.request", return_value=ok) as req:
            s = self.sendung(dl=self.dpd, pakete=[{"gewicht_kg": 2}])
            self.assertEqual(s.sendungsnummer, "09981122334455")
            self.assertEqual(req.call_args.kwargs["headers"]["UserCredentials-Token"], "geheimnis-456")
            S.stornieren(s, self.lg, "Test")
            self.assertEqual(req.call_args.kwargs["json"]["OrderAction"], "cancelOrder")
        fehler = _antwort(200, {"ErrorDataList": [{"ErrorMsgLong": "Invalid zip code for city"}]})
        with mock.patch("requests.request", return_value=fehler):
            with self.assertRaisesMessage(AdresseUngueltig, "(DPD)"):
                self.sendung(lf=s.lieferung, dl=self.dpd, pakete=[{"gewicht_kg": 2}])

    def test_storno_fehler_beim_dienstleister(self):
        self.http_dienstleister(self.dhl, "DHL")
        ok = _antwort(200, {"items": [{"shipmentNo": "1", "label": {"b64": base64.b64encode(_pdf()).decode()}}]})
        with mock.patch("requests.request", return_value=ok):
            s = self.sendung()
        with mock.patch("requests.request", side_effect=requests.Timeout()):
            with self.assertRaises(Zeitueberschreitung):
                S.stornieren(s, self.lg, "Test")
        s.refresh_from_db()
        self.assertEqual(s.status, St.ANGELEGT)
        self.assertTrue(s.protokoll.filter(aktion=P.FEHLER, text__startswith="Storno abgelehnt").exists())


# ---------------------------------------------------------------- GoBD und Verschlüsselung

class GoBDTests(Basis):
    def _sql_scheitert(self, sql, parameter=()):
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as c:
                c.execute(sql, parameter)

    def test_trigger(self):
        s = self.sendung()
        S.verfolgen(s, self.lg)
        self._sql_scheitert("UPDATE paketversand_versandprotokoll SET text = 'x'")
        self._sql_scheitert("DELETE FROM paketversand_versandprotokoll")
        self._sql_scheitert("UPDATE paketversand_trackingereignis SET text = 'x'")
        self._sql_scheitert("UPDATE paketversand_packstueck SET gewicht_kg = 9")
        self._sql_scheitert("DELETE FROM paketversand_packstueck")
        self._sql_scheitert("DELETE FROM paketversand_sendung WHERE id = %s", [s.pk])
        self._sql_scheitert("UPDATE paketversand_sendung SET sendungsnummer = 'X' WHERE id = %s", [s.pk])
        self._sql_scheitert("UPDATE paketversand_sendung SET etikett_sha256 = 'X' WHERE id = %s", [s.pk])
        self._sql_scheitert("UPDATE paketversand_sendung SET lieferung_id = lieferung_id + 1 WHERE id = %s", [s.pk])
        S.stornieren(s, self.lg, "Test")
        self._sql_scheitert("UPDATE paketversand_sendung SET status = 'ANGELEGT' WHERE id = %s", [s.pk])
        with self.assertRaises(DatabaseError), transaction.atomic():
            Versandprotokoll.objects.filter(sendung=s).update(text="geändert")
        self.assertIn("paketversand_sendung_gobd", call_command_trigger_liste())

    def test_zugangsdaten_verschluesselt(self):
        from apps.postfach.krypto import PRAEFIX

        self.http_dienstleister(self.dhl, "DHL")
        with connection.cursor() as c:
            c.execute("SELECT passwort, api_schluessel, api_geheimnis, benutzername "
                      "FROM paketversand_versanddienstleister WHERE id = %s", [self.dhl.pk])
            roh = c.fetchone()
        self.assertTrue(all(w.startswith(PRAEFIX) for w in roh[:3]), roh)
        self.assertNotIn("geheim-Passwort-1", "".join(roh))
        self.assertEqual(roh[3], "pyron-user")
        self.assertEqual(Versanddienstleister.objects.get(pk=self.dhl.pk).passwort, "geheim-Passwort-1")


def call_command_trigger_liste():
    from apps.core.management.commands.erp_pruefen import PFLICHT_TRIGGER

    return PFLICHT_TRIGGER


# ---------------------------------------------------------------- Oberfläche und Rechte

class OberflaecheTests(Basis):
    def test_erfassung_detail_aktionen(self):
        lf = self.lieferung()
        self.client.force_login(self.lg)
        self.assertEqual(self.client.get(reverse("paketversand:neu")).status_code, 200)
        self.assertContains(self.client.get(reverse("paketversand:neu") + "?lieferschein=" + lf.beleg.nummer),
                            lf.name)
        daten = {"lieferung": lf.pk, "dienstleister": self.dhl.pk, "produkt": "", "etikett_format": "",
                 "name": lf.name, "zusatz": "", "strasse": lf.strasse, "plz": lf.plz, "ort": lf.ort, "land": "de",
                 "email": "", "telefon": "", "zeilen": "2", "gewicht_kg_0": "2,5", "gewicht_kg_1": "1",
                 "laenge_cm_1": "30", "breite_cm_1": "20", "hoehe_cm_1": "10"}
        r = self.client.post(reverse("paketversand:neu"), {**daten, "anzahl": "4", "zeilen_neu": "1"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'name="gewicht_kg_3"')
        self.assertFalse(Sendung.objects.exists())
        r = self.client.post(reverse("paketversand:neu"), {**daten, "plz": "1"})
        self.assertContains(r, "Adresse ungültig")
        r = self.client.post(reverse("paketversand:neu"), daten)
        s = Sendung.objects.get()
        self.assertRedirects(r, reverse("paketversand:detail", args=[s.pk]))
        self.assertEqual(s.packstuecke.count(), 2)
        self.assertContains(self.client.get(reverse("paketversand:detail", args=[s.pk])), s.sendungsnummer)
        etikett = self.client.get(reverse("paketversand:etikett", args=[s.pk]))
        self.assertEqual(etikett["Content-Type"], "application/pdf")
        self.client.post(reverse("paketversand:gedruckt", args=[s.pk]))
        self.client.post(reverse("paketversand:verfolgen", args=[s.pk]))
        s.refresh_from_db()
        self.assertEqual(s.status, St.GEDRUCKT)
        self.assertEqual(s.ereignisse.count(), 1)
        self.client.post(reverse("paketversand:stornieren", args=[s.pk]), {"grund": "Test"})
        s.refresh_from_db()
        self.assertEqual(s.status, St.STORNIERT)
        # Lieferschein: Schaltfläche und Block „Paketsendungen und Packstücke“
        seite = self.client.get(reverse("vertrieb:lieferschein", args=[lf.pk]))
        self.assertContains(seite, "Paketsendung")
        self.assertContains(seite, "Paketsendungen und Packstücke")
        self.assertContains(seite, s.nummer)
        for name in ("paketversand:index", "paketversand:dienstleister", "paketversand:protokoll"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        self.assertEqual(self.client.get(reverse("paketversand:index") + "?status=STORNIERT&von=xx").status_code, 200)

    def test_dienstleister_bearbeiten(self):
        from apps.postfach.krypto import PRAEFIX

        self.client.force_login(self.admin)
        url = reverse("paketversand:dienstleister_bearbeiten", args=[self.dhl.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        daten = {"name": "DHL Paket", "adapter": "DHL", "sandbox": "on", "api_url": "", "benutzername": "u",
                 "passwort": "pw-geheim-99", "api_schluessel": "", "api_geheimnis": "", "kundennummer": "",
                 "abrechnungsnummer": "33333333330101", "produkt": "V01PAK", "etikett_format": "PDF",
                 "etikettenvorlage": "", "tracking_url": self.dhl.tracking_url, "max_gewicht_kg": "31.5",
                 "reihenfolge": "10", "aktiv": "on"}
        self.assertRedirects(self.client.post(url, daten), reverse("paketversand:dienstleister"))
        with connection.cursor() as c:
            c.execute("SELECT passwort FROM paketversand_versanddienstleister WHERE id = %s", [self.dhl.pk])
            self.assertTrue(c.fetchone()[0].startswith(PRAEFIX))
        seite = self.client.get(url)
        self.assertNotContains(seite, "pw-geheim-99")
        self.assertContains(seite, "gespeichert")
        # leeres Passwortfeld = unverändert
        self.client.post(url, {**daten, "passwort": ""})
        self.assertEqual(Versanddienstleister.objects.get(pk=self.dhl.pk).passwort, "pw-geheim-99")
        eintrag = Versandprotokoll.objects.filter(aktion=P.ZUGANG).order_by("pk").first()
        self.assertIn("passwort", eintrag.daten["geheimnisse_geaendert"])
        self.assertNotIn("pw-geheim-99", str(eintrag.daten) + eintrag.text)
        self.assertNotContains(self.client.get(reverse("paketversand:protokoll")), "pw-geheim-99")

    def test_rechte(self):
        s = self.sendung()
        self.client.force_login(self.buha)  # Buchhaltung: kein Modulrecht
        self.assertEqual(self.client.get(reverse("paketversand:index")).status_code, 403)
        for benutzer in (self.gast, self.leitung):
            self.client.force_login(benutzer)
            self.assertEqual(self.client.get(reverse("paketversand:detail", args=[s.pk])).status_code, 200)
            self.assertEqual(self.client.get(reverse("paketversand:neu")).status_code, 403)
            self.assertEqual(self.client.post(reverse("paketversand:verfolgen", args=[s.pk])).status_code, 403)
            self.assertEqual(self.client.get(reverse("paketversand:dienstleister_bearbeiten",
                                                     args=[self.dhl.pk])).status_code, 403)
        self.client.force_login(self.vt)  # Vertrieb: anlegen, aber kein Storno
        self.assertEqual(self.client.post(reverse("paketversand:stornieren", args=[s.pk]),
                                          {"grund": "x"}).status_code, 403)
        self.client.force_login(self.lg)
        self.assertEqual(self.client.post(reverse("paketversand:stornieren", args=[s.pk]),
                                          {"grund": "x"}).status_code, 302)
        self.assertEqual(self.client.get(reverse("paketversand:dienstleister_bearbeiten",
                                                 args=[self.dhl.pk])).status_code, 403)


# ---------------------------------------------------------------- REST-API

class ApiTests(Basis):
    def setUp(self):
        super().setUp()
        self.api = APIClient()

    @staticmethod
    def _liste(r):
        daten = r.json()
        return daten["results"] if isinstance(daten, dict) else daten

    def test_anlegen_etikett_storno(self):
        lf = self.lieferung()
        self.api.force_authenticate(self.lg)
        r = self.api.post(f"{API}/sendungen/", {"lieferung": lf.pk, "dienstleister": self.dhl.pk}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        s = r.json()
        self.assertTrue(s["nummer"].startswith("SEND-"))
        self.assertGreaterEqual(len(s["packstuecke"]), 1)
        self.assertEqual(s["lieferschein"], lf.beleg.nummer)
        r = self.api.post(f"{API}/sendungen/", {"lieferung": lf.pk, "dienstleister": self.dhl.pk}, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertIn("bereits die Sendung", r.json()["fehler"])
        r = self.api.get(f"{API}/sendungen/{s['id']}/etikett/")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.assertEqual(self.api.delete(f"{API}/sendungen/{s['id']}/").status_code, 405)
        self.assertEqual(self.api.post(f"{API}/sendungen/{s['id']}/verfolgen/").status_code, 200)
        self.assertEqual(self.api.post(f"{API}/sendungen/{s['id']}/stornieren/", {}, format="json").status_code, 400)
        r = self.api.post(f"{API}/sendungen/{s['id']}/stornieren/", {"grund": "API-Test"}, format="json")
        self.assertEqual((r.status_code, r.json()["status"]), (200, "STORNIERT"))
        r = self.api.post(f"{API}/sendungen/{s['id']}/drucken/", {}, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.api.get(f"{API}/sendungen/?status=UNSINN").status_code, 400)
        self.assertEqual(len(self._liste(self.api.get(f"{API}/sendungen/?status=STORNIERT"))), 1)
        self.assertEqual(len(self._liste(self.api.get(f"{API}/sendungen/?aktiv=ja"))), 0)
        aktionen = {e["aktion"] for e in self._liste(self.api.get(f"{API}/protokoll/?sendung={s['id']}"))}
        self.assertTrue({"ANGELEGT", "ETIKETT", "STORNIERT"} <= aktionen)

    def test_fehlerfaelle_409(self):
        lf = self.lieferung()
        self.api.force_authenticate(self.lg)
        r = self.api.post(f"{API}/sendungen/", {"lieferung": lf.pk, "dienstleister": self.dhl.pk,
                                                "empfaenger": {"plz": "12"}}, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertIn("Adresse ungültig", r.json()["fehler"])
        self.http_dienstleister(self.dhl, "DHL")
        with mock.patch("requests.request", side_effect=requests.Timeout()):
            r = self.api.post(f"{API}/sendungen/", {"lieferung": lf.pk, "dienstleister": self.dhl.pk,
                                                    "pakete": [{"gewicht_kg": "1.5"}]}, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertIn("keine Antwort", r.json()["fehler"])
        r = self.api.post(f"{API}/sendungen/", {"lieferung": lf.pk, "dienstleister": self.dhl.pk,
                                                "pakete": [{"gewicht_kg": "1", "laenge_cm": 900}]}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_dienstleister_geheimnisse_und_rechte(self):
        self.api.force_authenticate(self.vt)
        r = self.api.get(f"{API}/dienstleister/")
        self.assertEqual(r.status_code, 200)
        eintrag = next(d for d in self._liste(r) if d["code"] == "DHL")
        for feld in ("passwort", "api_schluessel", "api_geheimnis"):
            self.assertNotIn(feld, eintrag)
        self.assertEqual(eintrag["zugang"]["passwort"], "–")
        self.assertEqual(self.api.patch(f"{API}/dienstleister/{self.dhl.pk}/", {"produkt": "X"},
                                        format="json").status_code, 403)
        self.api.force_authenticate(self.admin)
        r = self.api.patch(f"{API}/dienstleister/{self.dhl.pk}/", {"passwort": "api-geheim-7", "produkt": "V62WP"},
                           format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotIn("api-geheim-7", r.content.decode())
        self.assertEqual(r.json()["zugang"]["passwort"], "gespeichert")
        self.assertEqual(Versanddienstleister.objects.get(pk=self.dhl.pk).passwort, "api-geheim-7")
        r = self.api.patch(f"{API}/dienstleister/{self.dhl.pk}/", {"tracking_url": "https://x.de"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.api.delete(f"{API}/dienstleister/{self.dhl.pk}/").status_code, 405)

    def test_rechte_api(self):
        s = self.sendung()
        self.api.force_authenticate(self.buha)
        self.assertEqual(self.api.get(f"{API}/sendungen/").status_code, 403)
        self.api.force_authenticate(self.gast)
        self.assertEqual(self.api.get(f"{API}/sendungen/{s.pk}/").status_code, 200)
        self.assertEqual(self.api.get(f"{API}/sendungen/{s.pk}/etikett/").status_code, 200)
        self.assertEqual(self.api.post(f"{API}/sendungen/{s.pk}/verfolgen/").status_code, 403)
        self.api.force_authenticate(self.vt)
        self.assertEqual(self.api.post(f"{API}/sendungen/{s.pk}/stornieren/", {"grund": "x"},
                                       format="json").status_code, 403)


# ---------------------------------------------------------------- Query-Budget der Listen

class QueryBudgetTests(Basis):
    BUDGET = 15

    def test_listen_hoechstens_15_queries(self):
        for _ in range(3):
            s = self.sendung()
            S.verfolgen(s, self.lg)
        self.client.force_login(self.admin)
        api = APIClient()
        api.force_authenticate(self.admin)
        seiten = [(self.client, reverse("paketversand:index")),
                  (self.client, reverse("paketversand:index") + "?status=ANGELEGT&q=SEND"),
                  (self.client, reverse("paketversand:protokoll")),
                  (self.client, reverse("paketversand:dienstleister")),
                  (api, f"{API}/sendungen/"), (api, f"{API}/protokoll/"), (api, f"{API}/dienstleister/")]
        for client, url in seiten:
            client.get(url)  # Caches (Rechte, Menü) aufwärmen
            with self.subTest(url), CaptureQueriesContext(connection) as ctx:
                r = client.get(url)
            self.assertEqual(r.status_code, 200)
            self.assertLessEqual(len(ctx), self.BUDGET, f"{url}: {len(ctx)} Queries")
        self.assertEqual(Packstueck.objects.count(), 6)
