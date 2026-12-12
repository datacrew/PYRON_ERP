"""Tests Etiketten-Designer & Etikettendruck (P5 / A2).

Abgedeckt: Modelle/Formate (Standard-Schutz, Kopieren, Raster), Versionierung inkl. GoBD-Trigger, Rendering je
Barcode-Typ (SVG/PDF), EAN-13-Prüfziffer, Code-39-Zeichensatz, Variablen, ZPL, Datenquellen-Resolver je Kontext,
Startposition auf dem A4-Bogen, Rechte (lesen / drucken / Vorlagen pflegen / Quellrecht), Druck über das Druckmodul
(Fake-Adapter, PDF und Raw-ZPL), Protokoll, Oberfläche, REST-API und Query-Budget.
Optional (nur wenn ``zxingcpp`` und ``pdftoppm`` vorhanden): Strichcodes aus dem gerenderten PDF zurücklesen.
"""
import base64
import json
import shutil
import subprocess
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from pypdf import PdfReader
from rest_framework.test import APIClient

from apps.core.models import Rolle
from apps.core.performance import BUDGET_QUERIES_LISTE
from apps.druck.models import Belegart, Drucker, Druckauftrag, Druckregel
from apps.druck.tests import FakeAdapter
from apps.lager.models import Charge, Lagerplatz
from apps.stammdaten.models import Artikel
from apps.vertrieb.models import Lieferung
from apps.wareneingang.models import Wareneingang

from . import barcodes as B
from . import daten as D
from . import render as R
from . import services as S
from .models import (SCHEMA_VERSION, Etikettendruck, Etikettenformat, EtikettenFehler, Etikettenvorlage, Kontext,
                     VorlagenVersion)

MEDIA = tempfile.mkdtemp(prefix="erp-etiketten-test-")
F100, F62, FA4 = "Etikett 100 × 50 mm (Rolle)", "Etikett 62 × 29 mm (Rolle)", "A4-Bogen 3 × 7 (70 × 42,3 mm)"
F150 = "Etikett 100 × 150 mm (Versand)"

try:  # optional: Strichcodes aus dem PDF zurücklesen
    import zxingcpp
    from PIL import Image
except ImportError:  # pragma: no cover
    zxingcpp = None


def text(t, x=2, y=2, b=60, h=6, **kw):
    return {"typ": "text", "x": x, "y": y, "b": b, "h": h, "text": t, **kw}


def code(sym, wert, x=2, y=10, b=60, h=25, **kw):
    return {"typ": "barcode", "x": x, "y": y, "b": b, "h": h, "symbologie": sym, "wert": wert, **kw}


def inhalt(*elemente):
    return {"schema": SCHEMA_VERSION, "elemente": list(elemente)}


@override_settings(MEDIA_ROOT=MEDIA, ERP_DRUCK_SOFORT="ja")
class Basis(TestCase):
    """Grunddaten + eigene Benutzer je Rolle; Quelldaten über Demodaten nur, wo nötig (``DemoBasis``)."""
    demodaten = False

    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten" if cls.demodaten else "erp_grunddaten", verbosity=0)
        U = get_user_model()
        cls.admin = U.objects.create_superuser("et_admin", "eta@example.invalid", "geheim12345")

        def benutzer(name, *rollen):
            u = U.objects.create_user(name, f"{name}@example.invalid", "geheim12345")
            for r in rollen:
                Rolle.objects.get(name=r).benutzer.add(u)
            return u

        cls.lagerist = benutzer("et_lager", "Lagerist")   # lesen + drucken, nicht pflegen
        cls.leser = benutzer("et_leser", "Nur Lesen")      # nur lesen
        cls.terminal = benutzer("et_terminal", "Terminal")  # kein Etikettenrecht
        cls.f100 = Etikettenformat.objects.get(name=F100)
        cls.f62 = Etikettenformat.objects.get(name=F62)
        cls.fa4 = Etikettenformat.objects.get(name=FA4)

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.fake = FakeAdapter()
        p = mock.patch("apps.druck.adapter.adapter_holen", return_value=self.fake)
        p.start()
        self.addCleanup(p.stop)

    def vorlage(self, *elemente, name="Test", kontext=Kontext.FREI, fmt=None):
        return S.vorlage_anlegen(name=name, kontext=kontext, format=fmt or self.f100, benutzer=self.admin,
                                 inhalt=inhalt(*elemente))


class DemoBasis(Basis):
    demodaten = True

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.artikel = Artikel.objects.select_related("einheit").order_by("pk").first()
        cls.charge = Charge.objects.order_by("pk").first()
        cls.platz = Lagerplatz.objects.order_by("pk").first()
        cls.we = Wareneingang.objects.filter(positionen__isnull=False).distinct().order_by("pk").first()
        cls.lieferung = Lieferung.objects.order_by("pk").first()
        cls.v_artikel = Etikettenvorlage.objects.get(name="Artikel 100 × 50")


# ====================================================================== Modelle / Formate

class FormatTests(Basis):
    def test_standardformate_und_vorlagen_vorhanden(self):
        self.assertEqual(set(Etikettenformat.objects.filter(standard=True).values_list("name", flat=True)),
                         {F100, F62, FA4, F150, "Etikett 100 × 100 mm (Gefahrgut)"})
        self.assertEqual((self.f100.breite_mm, self.f100.hoehe_mm, self.f100.je_seite), (100, 50, 1))
        self.assertEqual((self.f62.breite_mm, self.f62.hoehe_mm), (62, 29))
        self.assertEqual((self.fa4.spalten, self.fa4.zeilen, self.fa4.je_seite, self.fa4.seite), (3, 7, 21, (210, 297)))
        self.assertTrue(Etikettenvorlage.objects.filter(standard=True).count() >= 7)
        for v in Etikettenvorlage.objects.filter(standard=True):
            self.assertEqual(v.version, 1)
            self.assertEqual(v.versionen.get().inhalt, v.inhalt)
        self.fa4.full_clean()

    def test_standard_nicht_loeschbar_nicht_aenderbar_aber_kopierbar(self):
        with self.assertRaises(EtikettenFehler):
            S.format_loeschen(self.fa4)
        with self.assertRaises(EtikettenFehler):
            S.format_pruefen_aenderbar(self.fa4)
        kopie = S.format_kopieren(self.fa4)
        self.assertEqual((kopie.name, kopie.standard, kopie.spalten, kopie.zeilen),
                         (f"{FA4} (Kopie)", False, 3, 7))
        self.assertEqual(S.format_kopieren(self.fa4).name, f"{FA4} (Kopie 2)")
        S.format_pruefen_aenderbar(kopie)
        S.format_loeschen(kopie)
        self.assertFalse(Etikettenformat.objects.filter(pk=kopie.pk).exists())

    def test_format_in_nutzung_nicht_loeschbar(self):
        fmt = S.format_kopieren(self.f100, "Eigenes")
        self.vorlage(fmt=fmt)
        with self.assertRaisesMessage(EtikettenFehler, "deaktivieren"):
            S.format_loeschen(fmt)

    def test_raster_position_und_platzpruefung(self):
        self.assertEqual(self.fa4.position(0), (0.0, float(self.fa4.rand_oben_mm)))
        x, y = self.fa4.position(4)  # 2. Zeile, 2. Spalte
        self.assertAlmostEqual(x, 70.0)
        self.assertAlmostEqual(y, float(self.fa4.rand_oben_mm) + 42.3)
        zu_gross = Etikettenformat(name="x", art="BOGEN", breite_mm=80, hoehe_mm=40, seite_breite_mm=210,
                                   seite_hoehe_mm=297, spalten=3, zeilen=7)
        with self.assertRaisesMessage(Exception, "passen nicht"):
            zu_gross.clean()
        rolle = Etikettenformat(name="r", art="ROLLE", breite_mm=50, hoehe_mm=30, spalten=4, zeilen=2)
        rolle.clean()
        self.assertEqual((rolle.spalten, rolle.zeilen, rolle.je_seite), (1, 1, 1))


# ====================================================================== Versionierung / GoBD

class VersionierungTests(Basis):
    def test_neue_version_nur_bei_aenderung(self):
        v = self.vorlage(text("A"))
        self.assertEqual((v.version, v.versionen.count()), (1, 1))
        v, neu = S.vorlage_speichern(v, self.admin, inhalt=inhalt(text("A")))
        self.assertFalse(neu)
        v, neu = S.vorlage_speichern(v, self.admin, beschreibung="nur Stammdaten")
        self.assertFalse(neu)
        v, neu = S.vorlage_speichern(v, self.admin, inhalt=inhalt(text("B")), kommentar="Text geändert")
        self.assertTrue(neu)
        self.assertEqual(v.version, 2)
        v2 = v.versionen.get(version=2)
        self.assertEqual((v2.schema_version, v2.kommentar, v2.erstellt_von), (SCHEMA_VERSION, "Text geändert",
                                                                              self.admin))
        self.assertEqual(len(v2.pruefsumme), 64)
        v, neu = S.vorlage_speichern(v, self.admin, format=self.f62)  # Formatwechsel = neue Version
        self.assertTrue(neu)
        self.assertEqual(v.versionen.get(version=3).format_name, F62)

    def test_wiederherstellen_und_kopieren(self):
        v = self.vorlage(text("Alt"))
        v, _ = S.vorlage_speichern(v, self.admin, inhalt=inhalt(text("Neu")))
        v, neu = S.version_wiederherstellen(v, 1, self.admin)
        self.assertTrue(neu)
        self.assertEqual((v.version, v.inhalt["elemente"][0]["text"]), (3, "Alt"))
        self.assertIn("v1", v.versionen.get(version=3).kommentar)
        with self.assertRaises(EtikettenFehler):
            S.version_wiederherstellen(v, 99, self.admin)
        kopie = S.vorlage_kopieren(v, self.admin)
        self.assertEqual((kopie.name, kopie.version, kopie.kopie_von_id, kopie.inhalt),
                         ("Test (Kopie)", 1, v.pk, v.inhalt))

    def test_standardvorlage_schreibgeschuetzt_aber_kopierbar(self):
        std = Etikettenvorlage.objects.filter(standard=True).first()
        with self.assertRaises(EtikettenFehler):
            S.vorlage_speichern(std, self.admin, inhalt=inhalt())
        kopie = S.vorlage_kopieren(std, self.admin, name="Meine Kopie")
        self.assertFalse(kopie.standard)
        kopie, neu = S.vorlage_speichern(kopie, self.admin, inhalt=inhalt(text("x")))
        self.assertTrue(neu)

    def test_versionen_und_protokoll_unveraenderlich(self):
        v = self.vorlage(text("A"))
        ver = v.versionen.get()
        with self.assertRaises(EtikettenFehler):
            ver.save()
        with self.assertRaises(EtikettenFehler):
            ver.delete()
        e = S.erzeugen(v, [], self.admin)
        p = S.protokollieren(v, e, self.admin)
        with self.assertRaises(EtikettenFehler):
            p.save()
        for tabelle, pk in (("etiketten_vorlagenversion", ver.pk), ("etiketten_etikettendruck", p.pk)):
            for sql in (f"UPDATE {tabelle} SET id = id WHERE id = %s", f"DELETE FROM {tabelle} WHERE id = %s"):
                with self.assertRaisesMessage(DatabaseError, "GoBD"), transaction.atomic(), \
                        connection.cursor() as c:
                    c.execute(sql, [pk])

    def test_inhalt_validierung(self):
        for falsch, meldung in (([], "JSON-Objekt"), ({"schema": 99}, "Schema-Version"),
                                (inhalt({"typ": "kreis"}), "unbekannter Typ"),
                                (inhalt(code("pdf417", "x")), "Barcode-Typ"),
                                (inhalt(text("x", b=0)), "größer als 0"),
                                (inhalt({"typ": "bild", "src": "http://example.com/a.png"}), "data-URI"),
                                (inhalt(*[text("x")] * (R.MAX_ELEMENTE + 1)), "Höchstens")):
            with self.subTest(meldung), self.assertRaisesMessage(EtikettenFehler, meldung):
                R.inhalt_pruefen(falsch)
        n = R.inhalt_pruefen(inhalt(dict(text("x"), unbekannt=1), text("y", id="e1")))
        self.assertNotIn("unbekannt", n["elemente"][0])
        self.assertEqual(len({e["id"] for e in n["elemente"]}), 2)


# ====================================================================== Barcodes / Rendering

class BarcodeTests(TestCase):
    def test_ean13_pruefziffer(self):
        self.assertEqual(B.ean13_pruefziffer("400638133393"), "1")
        self.assertEqual(B.ean13_pruefziffer("590123412345"), "7")
        self.assertEqual(B.ean13_normalisieren("400638133393"), "4006381333931")
        self.assertEqual(B.ean13_normalisieren("4006381333931"), "4006381333931")
        with self.assertRaisesMessage(EtikettenFehler, "Prüfziffer 2 ist falsch (richtig wäre 1)"):
            B.ean13_normalisieren("4006381333932")
        for falsch in ("12345", "40063813339A1", "40063813339311"):
            with self.assertRaises(EtikettenFehler):
                B.pruefen("ean13", falsch)

    def test_code39_zeichensatz_und_ascii(self):
        self.assertEqual(B.pruefen("code39", "ab-12"), "AB-12")
        self.assertEqual(B.pruefen("code39", "Müller"), "MUELLER")
        with self.assertRaisesMessage(EtikettenFehler, "unzulässige Zeichen"):
            B.pruefen("code39", "A_B")
        self.assertEqual(B.pruefen("code128", "Größe"), "Groesse")
        self.assertEqual(B.pruefen("qr", "Grüße"), "Grüße")  # QR bleibt UTF-8
        with self.assertRaisesMessage(EtikettenFehler, "kein Inhalt"):
            B.pruefen("qr", " ")
        with self.assertRaisesMessage(EtikettenFehler, "zu lang"):
            B.pruefen("code128", "x" * 81)

    def test_svg_je_symbologie(self):
        werte = {"code128": "A-10001", "ean13": "400638133393", "code39": "CH-0042", "datamatrix": "SN-000123",
                 "qr": "https://example.com/a?b=1"}
        for sym, wert in werte.items():
            with self.subTest(sym):
                svg = B.svg(sym, wert, 0, 0, 40, 20)
                self.assertIn("<rect", svg)
                if sym in B.LINEAR:
                    muster, klartext = B.linear_muster(sym, wert)
                    self.assertTrue(set(muster) <= {"0", "1"})
                    self.assertIn("<text", svg)
                else:
                    m = B.matrix(sym, wert)
                    self.assertEqual(len(m), len(m[0]))
        self.assertEqual(B.linear_muster("ean13", "400638133393")[1], "4006381333931")
        self.assertEqual(len(B.linear_muster("ean13", "4006381333931")[0]), 95)  # EAN-13: 95 Module

    def test_variablen_ersetzen(self):
        unbekannt = set()
        self.assertEqual(R.ersetzen("Art. {artikelnummer} / {gibtsnicht}!", {"artikelnummer": "A-1"}, unbekannt),
                         "Art. A-1 / !")
        self.assertEqual(unbekannt, {"gibtsnicht"})
        self.assertEqual(R.ersetzen("{a}{b}", {"a": None, "b": 3}), "3")
        self.assertEqual(R.variablen_im_inhalt(inhalt(text("{x} {y}"), code("qr", "{z}"))), {"x", "y", "z"})

    def test_etikett_svg_fehlerhafte_codes(self):
        i = R.inhalt_pruefen(inhalt(code("ean13", "{ean}")))
        hinweise = []
        svg = R.etikett_svg(i, 100, 50, {"ean": "123"}, hinweise=hinweise)  # Vorschau: Hinweis statt Abbruch
        self.assertTrue(hinweise and "<svg" in svg)
        with self.assertRaises(EtikettenFehler):
            R.etikett_svg(i, 100, 50, {"ean": "123"}, streng=True)  # Druck: Abbruch


class RenderTests(Basis):
    ALLE = [text("{artikelnummer} – Grüße", fett=True), code("code128", "{artikelnummer}", y=8, h=10),
            code("ean13", "{ean}", y=20, b=40, h=12), code("code39", "CH-0042", y=34, h=8),
            code("datamatrix", "{charge}", x=70, y=2, b=12, h=12), code("qr", "{bezeichnung}", x=70, y=20, b=20, h=20),
            {"typ": "linie", "x": 0, "y": 45, "b": 100, "h": 0, "staerke": 0.5},
            {"typ": "rahmen", "x": 1, "y": 1, "b": 98, "h": 48, "radius": 2},
            {"typ": "bild", "x": 85, "y": 42, "b": 10, "h": 6,
             "src": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="}]
    DATEN = {"artikelnummer": "A-10001", "ean": "4006381333931", "charge": "CH-2026-0042",
             "bezeichnung": "Sechskantschraube M8"}

    def test_pdf_und_svg_alle_elemente(self):
        i = R.inhalt_pruefen(inhalt(*self.ALLE))
        svg = R.etikett_svg(i, 100, 50, self.DATEN, streng=True)
        self.assertIn('viewBox="0 0 100 50"', svg)
        self.assertIn("A-10001 – Grüße", svg)
        self.assertIn("<image", svg)
        pdf = R.pdf(i, self.f100, [self.DATEN, self.DATEN])
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertEqual(len(PdfReader(BytesIO(pdf)).pages), 2)

    def test_zpl(self):
        i = R.inhalt_pruefen(inhalt(*self.ALLE))
        zpl, hinweise = R.zpl(i, self.f100, [self.DATEN, dict(self.DATEN, artikelnummer="A-2")], dpi=203)
        self.assertEqual(zpl.count("^XA"), 2)
        self.assertEqual(zpl.count("^XZ"), 2)
        self.assertIn("^CI28", zpl)
        self.assertIn("^PW799", zpl)  # 100 mm bei 203 dpi
        self.assertIn("^LL400", zpl)
        for befehl in ("^BC", "^BE", "^B3", "^BX", "^BQ", "^GB", "^A0", "^FH"):
            self.assertIn(befehl, zpl, befehl)
        self.assertIn("400638133393", zpl)  # EAN ohne Prüfziffer (rechnet der Drucker)
        self.assertIn("A-2", zpl)
        self.assertTrue(any("Bild" in h for h in hinweise))  # Bilder in ZPL nicht unterstützt
        zpl300, _ = R.zpl(i, self.f100, [self.DATEN], dpi=300)
        self.assertIn("^PW1181", zpl300)

    def test_startposition_a4(self):
        v = self.vorlage(text("{datum}"), fmt=self.fa4)
        e = S.erzeugen(v, [], self.admin, anzahl=3, startposition=20)
        self.assertEqual((e["etiketten"], e["start"]), (3, 20))  # 20, 21, dann neue Seite
        with self.assertRaisesMessage(EtikettenFehler, "zwischen 1 und 21"):
            S.erzeugen(v, [], self.admin, startposition=22)
        rolle = self.vorlage(text("x"), name="Rolle")
        self.assertEqual(S.erzeugen(rolle, [], self.admin, startposition=1)["start"], 1)

    @override_settings(ERP_ETIKETTEN_MAX=5)
    def test_obergrenze(self):
        v = self.vorlage(text("x"))
        with self.assertRaisesMessage(EtikettenFehler, "zwischen 1 und 5"):
            S.erzeugen(v, [], self.admin, anzahl=6)

    def test_unbekannte_variable_hinweis(self):
        v = self.vorlage(text("{gibtsnicht}"))
        e = S.erzeugen(v, [], self.admin)
        self.assertIn("gibtsnicht", e["hinweise"][0])

    @unittest.skipUnless(zxingcpp and shutil.which("pdftoppm"), "zxingcpp/pdftoppm nicht installiert")
    def test_codes_aus_pdf_lesbar(self):  # pragma: no cover – optional
        i = R.inhalt_pruefen(inhalt(code("code128", "A-10001", y=2, h=12), code("ean13", "400638133393", y=16, h=14),
                                    code("code39", "CH-0042", y=32, h=12), code("qr", "Grüße", x=70, y=2, b=25, h=25),
                                    code("datamatrix", "SN-000123", x=72, y=30, b=16, h=16)))
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "e.pdf").write_bytes(R.pdf(i, self.f100, [{}]))
            subprocess.run(["pdftoppm", "-r", "300", "-png", "e.pdf", "s"], cwd=tmp, check=True)
            bild = Image.open(next(Path(tmp).glob("s*.png")))
            gelesen = {r.text for r in zxingcpp.read_barcodes(bild)}
        self.assertTrue({"A-10001", "4006381333931", "CH-0042", "Grüße", "SN-000123"} <= gelesen, gelesen)


# ====================================================================== Datenquellen

class ResolverTests(DemoBasis):
    def test_resolver_je_kontext(self):
        a = D.aufloesen(Kontext.ARTIKEL, [self.artikel.pk], self.admin, menge="5")[0]
        self.assertEqual((a["artikelnummer"], a["menge"]), (self.artikel.artikelnummer, "5"))
        self.assertTrue(a["firma"] and a["datum"])
        c = D.aufloesen(Kontext.CHARGE, [self.charge.pk], self.admin)[0]
        self.assertEqual((c["charge"], c["artikelnummer"]), (self.charge.chargennummer,
                                                             self.charge.artikel.artikelnummer))
        p = D.aufloesen(Kontext.LAGERPLATZ, [self.platz.pk], self.admin)[0]
        self.assertEqual(p["lagerplatz"], self.platz.code)
        w = D.aufloesen(Kontext.WARENEINGANG, [self.we.pk], self.admin)
        self.assertEqual(len(w), self.we.positionen.count())
        self.assertEqual(w[0]["we_nummer"], self.we.nummer)
        Lieferung.objects.filter(pk=self.lieferung.pk).update(packstuecke=3)
        lf = D.aufloesen(Kontext.PACKSTUECK, [self.lieferung.pk], self.admin)
        self.assertEqual([x["packstueck_nr"] for x in lf], ["1", "2", "3"])
        self.assertEqual(lf[0]["packstueck_anzahl"], "3")
        self.assertEqual(D.aufloesen(Kontext.FREI, [], self.admin)[0].keys(), D.allgemein().keys())
        pos = self.inventurposition()
        i = D.aufloesen(Kontext.INVENTUR, [pos.pk], self.admin)[0]
        self.assertEqual((i["position_code"], i["inventur_nummer"]), (f"INVP-{pos.pk}", pos.inventur.nummer))
        self.assertNotIn("sollmenge", i)  # Blindzählung: kein Buchbestand auf dem Zähletikett

    def versand_packstueck(self):
        from apps.paketversand.models import Packstueck, Sendung, Versanddienstleister

        s = Sendung.objects.create(nummer="SEND-T-1", lieferung=self.lieferung, adapter="MOCK",
                                   dienstleister=Versanddienstleister.objects.get(code="DHL"), empfaenger_name="Test",
                                   empfaenger_strasse="Hauptstr. 1", empfaenger_plz="80331", empfaenger_ort="München",
                                   sendungsnummer="00340434161094000001")
        return Packstueck.objects.create(sendung=s, lfd_nr=1, gewicht_kg=2, paketnummer=s.sendungsnummer)

    def inventurposition(self):
        from apps.lager import inventur as INV

        inv = INV.anlegen(self.platz.lagerort, benutzer=self.admin)
        return inv.positionen.select_related("inventur").first()

    def test_reihenfolge_ids_und_fehler(self):
        ids = list(Artikel.objects.order_by("-pk").values_list("pk", flat=True)[:3])
        nummern = [d["artikelnummer"] for d in D.aufloesen(Kontext.ARTIKEL, ids, self.admin)]
        self.assertEqual(nummern, [Artikel.objects.get(pk=i).artikelnummer for i in ids])
        self.assertEqual(D.ids_lesen("3, 1;3,,2"), [3, 1, 2])
        with self.assertRaises(EtikettenFehler):
            D.ids_lesen("1,x")
        with self.assertRaisesMessage(EtikettenFehler, "nicht gefunden"):
            D.aufloesen(Kontext.ARTIKEL, [999999], self.admin)
        with self.assertRaisesMessage(EtikettenFehler, "Keine Datensätze"):
            D.aufloesen(Kontext.ARTIKEL, [], self.admin)

    def gefahrgut_artikel(self):
        """Gefahrgutdaten (P5 E4) aus dem UN-Grunddatensatz 1203 für die Gefahrgut-Standardvorlagen."""
        from apps.gefahrgut.models import ArtikelGefahrgut, UNNummer

        g = ArtikelGefahrgut(artikel=self.artikel)
        g.von_un_eintrag(UNNummer.objects.get(un_nummer="1203", variante=""))
        g.save()
        return g

    def test_standardvorlagen_drucken_mit_echten_daten(self):
        faelle = {"ARTIKEL": self.artikel.pk, "CHARGE": self.charge.pk, "LAGERPLATZ": self.platz.pk,
                  "WARENEINGANG": self.we.pk, "PACKSTUECK": self.lieferung.pk,
                  "INVENTUR": self.inventurposition().pk, "VERSAND": self.versand_packstueck().pk, "GEFAHRGUT": self.gefahrgut_artikel().pk}
        for v in Etikettenvorlage.objects.filter(standard=True).select_related("format"):
            with self.subTest(v.name):
                ids = [faelle[v.kontext]]
                if v.kontext == "ARTIKEL" and "EAN" in v.name:
                    Artikel.objects.filter(pk=self.artikel.pk).update(ean="4006381333931")
                if v.kontext == "CHARGE" and "Seriennummer" in v.name:
                    Charge.objects.filter(pk=self.charge.pk).update(art="SERIENNUMMER")
                e = S.erzeugen(v, ids, self.admin)
                self.assertTrue(e["daten"].startswith(b"%PDF"))
                z = S.erzeugen(v, ids, self.admin, ausgabe="ZPL")
                self.assertTrue(z["daten"].startswith(b"^XA"))

    def test_quellrecht(self):
        u = get_user_model().objects.create_user("et_nurprod", "p@example.invalid", "geheim12345")
        Rolle.objects.get(name="Terminal").benutzer.add(u)
        with self.assertRaises(D.KeinQuellrecht):
            D.aufloesen(Kontext.PACKSTUECK, [self.lieferung.pk], u)


# ====================================================================== Rechte / Druck über A1

class RechteDruckTests(DemoBasis):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.laser = Drucker.objects.create(name="Etiketten Laser", warteschlange="Etik_Laser")
        cls.zebra = Drucker.objects.create(name="Zebra GK420", warteschlange="Zebra_ZPL", raw=True)

    def test_rechte_getrennt(self):
        self.assertTrue(S.darf_drucken(self.lagerist))
        self.assertFalse(S.darf_pflegen(self.lagerist))
        self.assertFalse(S.darf_drucken(self.leser))
        self.assertFalse(S.darf_pflegen(self.leser))
        self.assertTrue(S.darf_pflegen(self.admin))
        with self.assertRaises(S.KeinRecht):
            S.drucken(self.v_artikel, [self.artikel.pk], self.leser, an_drucker=False)

    def test_download_wird_protokolliert(self):
        e = S.drucken(self.v_artikel, [self.artikel.pk], self.lagerist, anzahl=2, an_drucker=False)
        self.assertIsNone(e["auftrag"])
        p = e["protokoll"]
        self.assertEqual((p.anzahl, p.gedruckt, p.vorlage_version, p.objekte, p.benutzer, p.ausgabe),
                         (2, False, 1, str(self.artikel.pk), self.lagerist, "PDF"))

    def test_druck_pdf_ueber_druckmodul(self):
        e = S.drucken(self.v_artikel, [self.artikel.pk], self.lagerist, drucker=self.laser)
        a = e["auftrag"]
        self.assertEqual((a.belegart, a.drucker, a.quelle, a.status), (Belegart.ETIKETT, self.laser, "etiketten",
                                                                       Druckauftrag.Status.GESENDET))
        self.assertTrue(self.fake.gesendet[0]["daten"].startswith(b"%PDF"))
        self.assertEqual(e["protokoll"].druckauftrag_id, a.pk)
        self.assertTrue(e["protokoll"].gedruckt)

    def test_raw_drucker_bekommt_zpl(self):
        e = S.drucken(self.v_artikel, [self.artikel.pk], self.lagerist, drucker=self.zebra, ausgabe="PDF")
        self.assertEqual(e["ausgabe"], "ZPL")
        self.assertTrue(e["auftrag"].raw)
        self.assertTrue(self.fake.gesendet[0]["daten"].startswith(b"^XA"))
        with self.assertRaisesMessage(EtikettenFehler, "kein Raw"):
            S.drucken(self.v_artikel, [self.artikel.pk], self.lagerist, drucker=self.laser, ausgabe="ZPL")

    def test_druckregel_etikett(self):
        with self.assertRaisesMessage(EtikettenFehler, "kein Standarddrucker"):
            S.drucken(self.v_artikel, [self.artikel.pk], self.lagerist)
        Druckregel.objects.create(belegart=Belegart.ETIKETT, drucker=self.zebra)
        e = S.drucken(self.v_artikel, [self.artikel.pk], self.lagerist)
        self.assertEqual(e["auftrag"].drucker, self.zebra)

    def test_druck_ohne_druckrecht_nur_download(self):
        u = get_user_model().objects.create_user("et_ohnedruck", "o@example.invalid", "geheim12345")
        from apps.core.rechte import modulrechte_setzen

        g = Rolle.objects.create(name="Nur Etiketten")
        modulrechte_setzen(g, {"etiketten": ["lesen", "anlegen"], "stammdaten": ["lesen"]})
        g.benutzer.add(u)
        with self.assertRaisesMessage(S.KeinRecht, "druck/anlegen"):
            S.drucken(self.v_artikel, [self.artikel.pk], u, drucker=self.laser)
        self.assertIsNone(S.drucken(self.v_artikel, [self.artikel.pk], u, an_drucker=False)["auftrag"])


# ====================================================================== Oberfläche

class OberflaecheTests(DemoBasis):
    def test_seiten_admin(self):
        self.client.force_login(self.admin)
        eigene = S.vorlage_kopieren(self.v_artikel, self.admin, name="Eigene")
        urls = [reverse("etiketten:index"), reverse("etiketten:formate"), reverse("etiketten:format_neu"),
                reverse("etiketten:vorlagen"), reverse("etiketten:vorlage_neu"),
                reverse("etiketten:vorlage", args=[self.v_artikel.pk]),
                reverse("etiketten:vorlage", args=[eigene.pk]),
                reverse("etiketten:designer", args=[eigene.pk]),
                reverse("etiketten:vorschau", args=[eigene.pk, "svg"]),
                reverse("etiketten:vorschau", args=[eigene.pk, "pdf"]) + "?version=1",
                reverse("etiketten:protokoll"),
                reverse("etiketten:drucken") + f"?kontext=ARTIKEL&ids={self.artikel.pk}",
                reverse("etiketten:drucken") + f"?kontext=CHARGE&ids={self.charge.pk}",
                reverse("etiketten:drucken") + f"?kontext=LAGERPLATZ&lagerort={self.platz.lagerort_id}",
                reverse("etiketten:drucken") + f"?kontext=WARENEINGANG&ids={self.we.pk}",
                reverse("etiketten:drucken") + f"?kontext=PACKSTUECK&ids={self.lieferung.pk}"]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        # Designer ist offline: keine externen Skripte/Styles
        html = self.client.get(reverse("etiketten:designer", args=[eigene.pk])).content.decode()
        self.assertIn("/static/etiketten/designer.js", html)
        self.assertNotRegex(html.split("<main", 1)[1].split("</main>", 1)[0], r'(src|href)="https?://')
        # Standardvorlage: Designer leitet um
        r = self.client.get(reverse("etiketten:designer", args=[self.v_artikel.pk]))
        self.assertRedirects(r, reverse("etiketten:vorlage", args=[self.v_artikel.pk]))

    def test_designer_vorschau_und_speichern(self):
        self.client.force_login(self.admin)
        v = S.vorlage_kopieren(self.v_artikel, self.admin, name="Eigene")
        url_v = reverse("etiketten:designer_vorschau", args=[v.pk])
        r = self.client.post(url_v, json.dumps({"inhalt": v.inhalt}), content_type="application/json")
        self.assertIn("<svg", r.json()["svg"])
        r = self.client.post(url_v, json.dumps({"inhalt": {"schema": 7}}), content_type="application/json")
        self.assertEqual(r.status_code, 409)
        neu = dict(v.inhalt, elemente=v.inhalt["elemente"] + [{"typ": "linie", "x": 1, "y": 1, "b": 20, "h": 0}])
        url_s = reverse("etiketten:designer_speichern", args=[v.pk])
        r = self.client.post(url_s, json.dumps({"inhalt": neu, "kommentar": "Linie"}), content_type="application/json")
        self.assertEqual((r.json()["version"], r.json()["neu"]), (2, True))
        r = self.client.post(url_s, json.dumps({"inhalt": neu}), content_type="application/json")
        self.assertFalse(r.json()["neu"])
        self.assertEqual(VorlagenVersion.objects.get(vorlage=v, version=2).kommentar, "Linie")

    def test_druckdialog_download_pdf_zpl_und_startposition(self):
        self.client.force_login(self.lagerist)
        url = reverse("etiketten:drucken")
        r = self.client.post(url, {"kontext": "ARTIKEL", "vorlage": self.v_artikel.pk, "ids": str(self.artikel.pk),
                                   "anzahl": 2, "startposition": 1, "ausgabe": "PDF", "ziel": "datei"})
        self.assertEqual(r["Content-Type"], "application/pdf")
        r = self.client.post(url, {"kontext": "ARTIKEL", "vorlage": self.v_artikel.pk, "ids": str(self.artikel.pk),
                                   "anzahl": 1, "startposition": 1, "ausgabe": "ZPL", "ziel": "datei"})
        self.assertTrue(r.content.startswith(b"^XA"))
        a4 = Etikettenvorlage.objects.get(name="Artikel EAN-13 A4-Bogen")
        Artikel.objects.filter(pk=self.artikel.pk).update(ean="4006381333931")
        r = self.client.post(url, {"kontext": "ARTIKEL", "vorlage": a4.pk, "ids": str(self.artikel.pk),
                                   "anzahl": 1, "startposition": 8, "ausgabe": "PDF", "ziel": "datei"})
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertEqual(Etikettendruck.objects.order_by("-pk").first().startposition, 8)
        self.assertEqual(Etikettendruck.objects.filter(benutzer=self.lagerist).count(), 3)

    def test_buttons_an_quellseiten(self):
        self.client.force_login(self.admin)
        urls = [reverse("stammdaten:artikel_bearbeiten", args=[self.artikel.pk]),
                reverse("lager:artikel", args=[self.artikel.pk]),
                reverse("lager:charge_detail", args=[self.charge.pk]),
                reverse("lager:charge_bearbeiten", args=[self.charge.pk]),
                reverse("wareneingang:detail", args=[self.we.pk]),
                reverse("vertrieb:lieferschein", args=[self.lieferung.pk]),
                reverse("lager:lagerort_bearbeiten", args=[self.platz.lagerort_id])]
        for url in urls:
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertContains(r, "/etiketten/drucken/", msg_prefix=url)
        # ohne Etikettenrecht keine Schaltfläche
        u = get_user_model().objects.create_user("et_nurlager", "l@example.invalid", "geheim12345")
        from apps.core.rechte import modulrechte_setzen

        g = Rolle.objects.create(name="Nur Lager")
        modulrechte_setzen(g, {"lager": ["lesen"]})
        g.benutzer.add(u)
        self.client.force_login(u)
        r = self.client.get(reverse("lager:charge_detail", args=[self.charge.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "/etiketten/drucken/")

    def test_rechte_oberflaeche(self):
        eigene = S.vorlage_kopieren(self.v_artikel, self.admin, name="Eigene")
        self.client.force_login(self.lagerist)  # drucken ja, pflegen nein
        self.assertEqual(self.client.get(reverse("etiketten:vorlagen")).status_code, 200)
        self.assertEqual(self.client.get(reverse("etiketten:designer", args=[eigene.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("etiketten:format_neu")).status_code, 403)
        self.assertEqual(self.client.post(reverse("etiketten:vorlage_kopieren", args=[eigene.pk])).status_code, 403)
        self.client.force_login(self.leser)  # nur lesen
        self.assertEqual(self.client.get(reverse("etiketten:index")).status_code, 200)
        self.assertEqual(self.client.get(reverse("etiketten:drucken") + "?kontext=ARTIKEL").status_code, 403)
        self.client.force_login(self.terminal)  # gar nichts
        self.assertEqual(self.client.get(reverse("etiketten:index")).status_code, 403)

    def test_standardformat_loeschen_abgelehnt(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("etiketten:format_loeschen", args=[self.fa4.pk]), follow=True)
        self.assertContains(r, "Standardformat")
        self.assertTrue(Etikettenformat.objects.filter(pk=self.fa4.pk).exists())
        r = self.client.post(reverse("etiketten:format_kopieren", args=[self.fa4.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Etikettenformat.objects.filter(name=f"{FA4} (Kopie)").exists())


# ====================================================================== REST-API

class ApiTests(DemoBasis):
    def api(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def test_formate(self):
        c = self.api(self.admin)
        r = c.get("/api/v1/etiketten/formate/?standard=ja")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["count"], 5)  # A4-Bogen, 100 × 50, 62 × 29, Versand 100 × 150 (E1), Gefahrgut 100 × 100 (E4)
        self.assertEqual(c.patch(f"/api/v1/etiketten/formate/{self.fa4.pk}/", {"name": "x"}).status_code, 409)
        self.assertEqual(c.delete(f"/api/v1/etiketten/formate/{self.fa4.pk}/").status_code, 409)
        r = c.post(f"/api/v1/etiketten/formate/{self.fa4.pk}/kopieren/", {"name": "Bogen eigen"})
        self.assertEqual(r.status_code, 201)
        pk = r.json()["id"]
        self.assertEqual(c.patch(f"/api/v1/etiketten/formate/{pk}/", {"rand_oben_mm": "5.00"}).status_code, 400)
        self.assertEqual(c.patch(f"/api/v1/etiketten/formate/{pk}/", {"rand_oben_mm": "1.00"}).status_code, 200)
        r = c.patch(f"/api/v1/etiketten/formate/{pk}/", {"breite_mm": "90"})  # passt nicht mehr auf A4
        self.assertEqual(r.status_code, 400)
        r = c.post("/api/v1/etiketten/formate/", {"name": "Rolle 50x30", "art": "ROLLE", "breite_mm": "50",
                                                  "hoehe_mm": "30"})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(c.delete(f"/api/v1/etiketten/formate/{r.json()['id']}/").status_code, 204)
        self.assertEqual(c.put(f"/api/v1/etiketten/formate/{pk}/", {}).status_code, 405)

    def test_vorlagen_versionierung_und_vorschau(self):
        c = self.api(self.admin)
        r = c.post("/api/v1/etiketten/vorlagen/", {"name": "API-Vorlage", "kontext": "ARTIKEL",
                                                   "format": self.f62.pk,
                                                   "inhalt": inhalt(text("{artikelnummer}"))}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        pk = r.json()["id"]
        self.assertEqual(r.json()["version"], 1)
        r = c.patch(f"/api/v1/etiketten/vorlagen/{pk}/", {"inhalt": inhalt(code("qr", "{artikelnummer}")),
                                                          "kommentar": "QR"}, format="json")
        self.assertEqual(r.json()["version"], 2)
        r = c.get(f"/api/v1/etiketten/vorlagen/{pk}/versionen/")
        self.assertEqual([v["version"] for v in r.json()["results"]], [2, 1])
        self.assertEqual(r.json()["results"][0]["kommentar"], "QR")
        r = c.post(f"/api/v1/etiketten/vorlagen/{pk}/wiederherstellen/", {"version": 1}, format="json")
        self.assertEqual(r.json()["version"], 3)
        r = c.get(f"/api/v1/etiketten/vorlagen/{pk}/vorschau/?art=svg")
        self.assertEqual(r["Content-Type"], "image/svg+xml; charset=utf-8")
        r = c.get(f"/api/v1/etiketten/vorlagen/{pk}/vorschau/?art=pdf&version=2")
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.assertEqual(c.get(f"/api/v1/etiketten/vorlagen/{pk}/vorschau/?art=png").status_code, 400)
        r = c.patch(f"/api/v1/etiketten/vorlagen/{pk}/", {"inhalt": {"schema": 2}}, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(c.patch(f"/api/v1/etiketten/vorlagen/{self.v_artikel.pk}/", {"aktiv": False},
                                 format="json").status_code, 409)
        self.assertEqual(c.delete(f"/api/v1/etiketten/vorlagen/{pk}/").status_code, 405)
        r = c.post(f"/api/v1/etiketten/vorlagen/{self.v_artikel.pk}/kopieren/", {}, format="json")
        self.assertEqual((r.status_code, r.json()["kopie_von"]), (201, self.v_artikel.pk))
        r = c.get("/api/v1/etiketten/vorlagen/variablen/")
        self.assertIn("artikelnummer", r.json()["variablen"]["ARTIKEL"])
        self.assertEqual(set(r.json()["symbologien"]), {"code128", "ean13", "code39", "datamatrix", "qr"})

    def test_drucken_und_protokoll(self):
        c = self.api(self.lagerist)
        url = f"/api/v1/etiketten/vorlagen/{self.v_artikel.pk}/drucken/"
        r = c.post(url, {"ids": [self.artikel.pk], "anzahl": 2}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(base64.b64decode(r.json()["daten_base64"]).startswith(b"%PDF"))
        self.assertEqual(r.json()["etiketten"], 2)
        r = c.post(url, {"ids": [self.artikel.pk], "ausgabe": "ZPL"}, format="json")
        self.assertTrue(base64.b64decode(r.json()["daten_base64"]).startswith(b"^XA"))
        zebra = Drucker.objects.create(name="Zebra API", warteschlange="Zebra_API", raw=True)
        r = c.post(url, {"ids": [self.artikel.pk], "ziel": "drucker", "drucker": zebra.pk}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertIsNone(r.json()["daten_base64"])
        self.assertEqual(Druckauftrag.objects.get(pk=r.json()["druckauftrag"]).drucker, zebra)
        self.assertEqual(c.post(url, {"ids": [999999]}, format="json").status_code, 409)
        r = c.get("/api/v1/etiketten/protokoll/?ausgabe=ZPL")
        self.assertEqual(r.json()["count"], 2)
        self.assertIn(c.delete(f"/api/v1/etiketten/protokoll/{r.json()['results'][0]['id']}/").status_code, (403, 405))

    def test_api_rechte(self):
        lager, leser, ohne = self.api(self.lagerist), self.api(self.leser), self.api(self.terminal)
        self.assertEqual(ohne.get("/api/v1/etiketten/vorlagen/").status_code, 403)
        self.assertEqual(leser.get("/api/v1/etiketten/vorlagen/").status_code, 200)
        self.assertEqual(leser.post(f"/api/v1/etiketten/vorlagen/{self.v_artikel.pk}/drucken/",
                                    {"ids": [self.artikel.pk]}, format="json").status_code, 403)
        self.assertEqual(lager.post("/api/v1/etiketten/vorlagen/", {"name": "x", "format": self.f100.pk},
                                    format="json").status_code, 403)
        self.assertEqual(lager.post(f"/api/v1/etiketten/vorlagen/{self.v_artikel.pk}/kopieren/", {},
                                    format="json").status_code, 403)
        self.assertEqual(lager.post(f"/api/v1/etiketten/formate/{self.fa4.pk}/kopieren/", {},
                                    format="json").status_code, 403)
        self.assertEqual(lager.get(f"/api/v1/etiketten/vorlagen/{self.v_artikel.pk}/versionen/").status_code, 200)
        # Druck an Drucker ohne „druck/anlegen“ → 403
        u = get_user_model().objects.create_user("et_api_ohnedruck", "x@example.invalid", "geheim12345")
        from apps.core.rechte import modulrechte_setzen

        g = Rolle.objects.create(name="API Etiketten")
        modulrechte_setzen(g, {"etiketten": ["lesen", "anlegen"], "stammdaten": ["lesen"]})
        g.benutzer.add(u)
        r = self.api(u).post(f"/api/v1/etiketten/vorlagen/{self.v_artikel.pk}/drucken/",
                             {"ids": [self.artikel.pk], "ziel": "drucker"}, format="json")
        self.assertEqual(r.status_code, 403)


# ====================================================================== Query-Budget

class QueryBudgetTests(DemoBasis):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        for i in range(12):
            v = S.vorlage_kopieren(cls.v_artikel, cls.admin, name=f"Budget {i}")
            S.protokollieren(v, S.erzeugen(v, [cls.artikel.pk], cls.admin), cls.admin)
            S.format_kopieren(cls.f100, f"Format {i}")

    def test_listen_im_budget(self):
        self.client.force_login(self.admin)
        api = APIClient()
        api.force_authenticate(self.admin)
        for url, client in ((reverse("etiketten:index"), self.client), (reverse("etiketten:formate"), self.client),
                            (reverse("etiketten:vorlagen"), self.client),
                            (reverse("etiketten:protokoll"), self.client),
                            (reverse("etiketten:vorlage", args=[self.v_artikel.pk]), self.client),
                            ("/api/v1/etiketten/formate/", api), ("/api/v1/etiketten/vorlagen/", api),
                            ("/api/v1/etiketten/protokoll/", api),
                            (f"/api/v1/etiketten/vorlagen/{self.v_artikel.pk}/versionen/", api)):
            client.get(url)  # Caches (Rechte, Mandant) aufwärmen
            with self.subTest(url), CaptureQueriesContext(connection) as ctx:
                r = client.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertLessEqual(len(ctx), BUDGET_QUERIES_LISTE, f"{url}: {len(ctx)} Queries")
