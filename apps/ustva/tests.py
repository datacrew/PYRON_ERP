"""Tests Umsatzsteuer-Meldungen (P5 E2): Kennzahlenzuordnung je Steuerschlüssel, Rundung, Korrekturmeldung (Kz 10),
ZM je USt-IdNr., OSS je Mitgliedstaat, Fristen, Freigabe → Abgabe, Änderungserkennung, GoBD-Trigger, Rechte, API,
Query-Budget. Schnelles Setup ohne Demodaten: Grunddaten + Geschäftsjahr 2026, Buchungen im November 2026."""
import xml.etree.ElementTree as ET
from datetime import date
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core.models import Mandant, Rolle
from apps.fibu import services as F
from apps.fibu.models import Steuerschluessel
from apps.stammdaten.models import Geschaeftspartner

from . import services as S
from .models import Steuerzuordnung, UStEinstellung, UStFehler, UStMeldezeile, UStMeldung, UStProtokoll, sha256

D = Decimal
JAHR, MONAT = 2026, 11
HEUTE = date(2026, 12, 12)
NS = "{http://www.elster.de/elsterxml/schema/v11}"


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        F.geschaeftsjahr_anlegen(JAHR)
        U = get_user_model()
        cls.buchhaltung = U.objects.create_user("ust_bh", password="x")
        cls.buchhaltung.groups.add(Rolle.objects.get(name="Buchhaltung"))
        cls.leitung = U.objects.create_user("ust_leitung", password="x")
        cls.leitung.groups.add(Rolle.objects.get(name="Leitung"))
        cls.vertrieb = U.objects.create_user("ust_vertrieb", password="x")
        cls.vertrieb.groups.add(Rolle.objects.get(name="Vertrieb"))
        cls.leser = U.objects.create_user("ust_leser", password="x")
        cls.leser.groups.add(Rolle.objects.get(name="Nur Lesen"))
        cls.gast = U.objects.create_user("ust_gast", password="x")
        Mandant.objects.filter(pk=Mandant.aktuell().pk).update(name="Musterwerk GmbH", strasse="Industriestraße 12",
                                                               plz="70565", ort="Stuttgart", ust_id="DE123456789")
        e = UStEinstellung.laden()
        e.steuernummer, e.berater_name = "9181081508155", "Kanzlei Beispiel"
        e.save()
        cls.wien = Geschaeftspartner.objects.create(name="Wiener Metall GmbH", ist_kunde=True, ust_id="ATU 1234 5678")
        cls.paris = Geschaeftspartner.objects.create(name="Métaux Paris SA", ist_kunde=True, ust_id="FR40303265045")

    def setUp(self):
        p = mock.patch("apps.ustva.services.heute", return_value=HEUTE)
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def buche(tag, nr, zeilen):
        return F.buchen(date(JAHR, MONAT, tag), nr, f"Test {nr}", zeilen)

    @classmethod
    def szenario(cls):
        """Ein Beleg je Steuerschlüssel (November 2026)."""
        b = cls.buche
        b(2, "U19", [{"konto": "1400", "soll": "1191.18"}, {"konto": "8400", "haben": "1000.99", "steuerschluessel": "U19"}])
        b(3, "U7", [{"konto": "1400", "soll": "214.54"}, {"konto": "8300", "haben": "200.50", "steuerschluessel": "U7"}])
        b(4, "IGL1", [{"konto": "1400", "soll": "5000.60", "partner": cls.wien},
                      {"konto": "8125", "haben": "5000.60", "steuerschluessel": "IGL"}])
        b(5, "IGL2", [{"konto": "1400", "soll": "800.40"},
                      {"konto": "8125", "haben": "800.40", "steuerschluessel": "IGL", "partner": cls.paris}])
        b(6, "AUS", [{"konto": "1400", "soll": "300"}, {"konto": "8120", "haben": "300", "steuerschluessel": "AUS"}])
        b(7, "V19", [{"konto": "3400", "soll": "500", "steuerschluessel": "V19"}, {"konto": "1600", "haben": "595"}])
        b(8, "IGE", [{"konto": "3400", "soll": "1000", "steuerschluessel": "IGE19"}, {"konto": "1600", "haben": "1000"}])
        b(9, "RC", [{"konto": "4900", "soll": "400", "steuerschluessel": "RC19"}, {"konto": "1600", "haben": "400"}])

    def assertDbFehler(self, funktion):
        with self.assertRaises(DatabaseError), transaction.atomic():
            funktion()

    def ustva(self, benutzer=None):
        return S.meldung_erzeugen(S.USTVA, JAHR, MONAT, benutzer or self.buchhaltung)

    def werte(self, m):
        return {z.kennzahl: z for z in m.zeilen.all()}

    def freigeben_und_abgeben(self, m):
        m = S.freigabe_dokumentieren(m, "StB Beispiel", HEUTE, "per E-Mail", self.buchhaltung)
        return S.abgeben(m, self.buchhaltung, transferticket="et123")


class RundungUndFristTests(TestCase):
    def test_rundung(self):
        self.assertEqual([S.bmg_abrunden(D(x)) for x in ("1000.99", "0.99", "-10.99", "-0.5", "0")],
                         [D(1000), D(0), D(-10), D(0), D(0)])
        self.assertEqual([S.euro_runden(D(x)) for x in ("5000.50", "5000.49", "-2.5")], [D(5001), D(5000), D(-3)])

    def test_zeitraeume_und_fristen(self):
        e = UStEinstellung(voranmeldung_quartal=False, dauerfristverlaengerung=False)
        self.assertEqual(S.zeitraum_grenzen(2026, S.QUARTAL, 4), (date(2026, 10, 1), date(2026, 12, 31)))
        self.assertEqual(S.zeitraum_grenzen(2026, S.MONAT, 2), (date(2026, 2, 1), date(2026, 2, 28)))
        with self.assertRaises(UStFehler):
            S.zeitraum_grenzen(2026, S.QUARTAL, 5)
        # 10.01.2027 ist ein Sonntag → Montag 11.01.2027
        self.assertEqual(S.abgabefrist(S.USTVA, date(2026, 12, 31), e), date(2027, 1, 11))
        e.dauerfristverlaengerung = True
        self.assertEqual(S.abgabefrist(S.USTVA, date(2026, 11, 30), e), date(2027, 1, 11))
        self.assertEqual(S.abgabefrist(S.ZM, date(2026, 11, 30), e), date(2026, 12, 25))
        self.assertEqual(S.abgabefrist(S.OSS, date(2026, 9, 30), e), date(2026, 11, 2))  # 31.10. = Samstag
        m = UStMeldung(zeitraumtyp=S.QUARTAL, periode=3)
        self.assertEqual(S.elster_zeitraum(m), "43")
        self.assertEqual(S.elster_zeitraum(UStMeldung(zeitraumtyp=S.MONAT, periode=1)), "01")


class KennzahlenTests(Basis):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.szenario()

    def test_kennzahlen_je_steuerschluessel(self):
        m = self.ustva()
        w = self.werte(m)
        erwartet = {"81": (D("1000.99"), D("1000"), D("190.00")), "86": (D("200.50"), D("200"), D("14.00")),
                    "41": (D("5801.00"), D("5801"), None), "43": (D("300.00"), D("300"), None),
                    "89": (D("1000.00"), D("1000"), D("190.00")), "84": (D("400.00"), D("400"), None)}
        for kz, (bem, wert, steuer) in erwartet.items():
            with self.subTest(kz):
                self.assertEqual((w[kz].bemessung, w[kz].wert, w[kz].steuer), (bem, wert, steuer))
        self.assertEqual({kz: w[kz].wert for kz in ("85", "66", "61", "67")},
                         {"85": D("76.00"), "66": D("95.00"), "61": D("190.00"), "67": D("76.00")})
        # Kz 83 = (190 + 14 + 190 + 76) − (95 + 190 + 76)
        self.assertEqual((w["83"].wert, m.summe_steuer), (D("109.00"), D("109.00")))
        self.assertEqual([z.kennzahl for z in m.zeilen.order_by("nr")],
                         ["81", "86", "41", "43", "89", "84", "85", "66", "61", "67", "83"])
        self.assertEqual(m.status, "ENTWURF")
        self.assertTrue(m.nummer.startswith("UST-2026-"))

    def test_rundung_steuer_aus_gerundeter_bmg_und_hinweis(self):
        # gebuchte Steuer 190,19 € vs. 190,00 € aus 1.000 € → < 1 € → kein Hinweis
        _, hinweise, *_ = S.berechne_ustva(date(JAHR, MONAT, 1), date(JAHR, MONAT, 30))
        self.assertEqual(hinweise, [])
        self.buche(20, "U19X", [{"konto": "1400", "soll": "100"},
                                {"konto": "8400", "haben": "90", "steuerschluessel": "U19", "steuer": "10"}])
        _, hinweise, *_ = S.berechne_ustva(date(JAHR, MONAT, 1), date(JAHR, MONAT, 30))
        self.assertEqual(len(hinweise), 1)
        self.assertIn("Kz 81", hinweise[0][1])

    def test_negative_bmg_wird_richtung_null_gerundet(self):
        self.buche(21, "GS", [{"konto": "8300", "soll": "300.70", "steuerschluessel": "U7"},
                              {"konto": "1400", "haben": "321.75"}])
        w = self.werte(self.ustva())
        self.assertEqual((w["86"].bemessung, w["86"].wert, w["86"].steuer), (D("-100.20"), D("-100"), D("-7.00")))

    def test_zm_je_ust_id(self):
        m = S.meldung_erzeugen(S.ZM, JAHR, MONAT, self.buchhaltung)
        z = [(x.ust_id, x.land, x.zm_art, x.bemessung, x.wert, x.partner_id) for x in m.zeilen.order_by("nr")]
        self.assertEqual(z, [("ATU12345678", "AT", "L", D("5000.60"), D("5001"), self.wien.pk),
                             ("FR40303265045", "FR", "L", D("800.40"), D("800"), self.paris.pk)])
        self.assertFalse(S.hat_fehler(S.pruefen(m)))
        csv = S.export_csv(m).splitlines()
        self.assertEqual(csv, ["Laenderkennzeichen,USt-IdNr.,Betrag(EUR),Art der Leistung", "AT,U12345678,5001,L",
                               "FR,40303265045,800,L"])

    def test_zm_sonstige_leistung_per_zuordnung_und_pruefung(self):
        rc = F.steuerschluessel("U19")
        sl = Steuerschluessel.objects.create(kontenrahmen=rc.kontenrahmen, code="SL", bezeichnung="Sonst. Leistung EU",
                                             art="FREI", kz_bemessung="21")
        S.zuordnung_speichern(sl, "S", "", self.buchhaltung)
        dk = Geschaeftspartner.objects.create(name="Inland GmbH", ist_kunde=True, ust_id="DE999999999")
        self.buche(22, "SL1", [{"konto": "1400", "soll": "250", "partner": dk},
                               {"konto": "8120", "haben": "250", "steuerschluessel": "SL"}])
        m = S.meldung_erzeugen(S.ZM, JAHR, MONAT)
        self.assertIn(("DE999999999", "S", D("250")), [(z.ust_id, z.zm_art, z.wert) for z in m.zeilen.all()])
        self.assertTrue(S.hat_fehler(S.pruefen(m)))
        self.assertEqual(self.werte(self.ustva())["21"].wert, D("250"))
        with self.assertRaises(UStFehler):
            S.zuordnung_speichern(sl, "S", "AT")

    def test_oss_je_mitgliedstaat_und_nicht_in_ustva(self):
        u19 = F.steuerschluessel("U19")
        for code, satz, land in (("OSSAT", "20", "AT"), ("OSSFR", "20", "FR"), ("OSSFR5", "5.5", "FR")):
            st = Steuerschluessel.objects.create(kontenrahmen=u19.kontenrahmen, code=code, bezeichnung=code, art="UST",
                                                 satz=D(satz), steuerkonto=u19.steuerkonto)
            S.zuordnung_speichern(st, "", land)
        self.buche(23, "O1", [{"konto": "1400", "soll": "120"}, {"konto": "8400", "haben": "100", "steuerschluessel": "OSSAT"}])
        self.buche(24, "O2", [{"konto": "1400", "soll": "60"}, {"konto": "8400", "haben": "50", "steuerschluessel": "OSSFR"}])
        self.buche(25, "O3", [{"konto": "1400", "soll": "105.50"},
                              {"konto": "8400", "haben": "100", "steuerschluessel": "OSSFR5"}])
        with self.assertRaises(UStFehler):
            S.meldung_erzeugen(S.OSS, JAHR, 4)
        e = UStEinstellung.laden()
        e.oss_teilnahme = True
        e.save()
        m = S.meldung_erzeugen(S.OSS, JAHR, 4)
        self.assertEqual(m.zeitraumtyp, "QUARTAL")
        self.assertEqual([(z.land, z.satz, z.bemessung, z.steuer) for z in m.zeilen.order_by("nr")],
                         [("AT", D("20.00"), D("100.00"), D("20.00")), ("FR", D("5.50"), D("100.00"), D("5.50")),
                          ("FR", D("20.00"), D("50.00"), D("10.00"))])
        self.assertEqual(m.summe_steuer, D("35.50"))
        # UStVA unverändert (Kz 81 nur der Inlandsumsatz)
        self.assertEqual(self.werte(self.ustva())["81"].wert, D("1000"))
        root = ET.fromstring(S.export_xml(m))
        self.assertEqual([p.findtext("Mitgliedstaat") for p in root.iter("Position")], ["AT", "FR", "FR"])
        with self.assertRaises(UStFehler):
            S.zuordnung_speichern(F.steuerschluessel("V19"), "", "AT")


class AblaufTests(Basis):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.szenario()

    def test_freigabe_abgabe_export(self):
        m = self.ustva()
        with self.assertRaises(UStFehler):
            S.abgeben(m, self.buchhaltung)  # ohne Freigabe
        with self.assertRaises(UStFehler):
            S.freigabe_dokumentieren(m, "", HEUTE)
        with self.assertRaises(UStFehler):
            S.freigabe_dokumentieren(m, "StB", date(2027, 1, 1))
        m = S.freigabe_dokumentieren(m, "StB Beispiel", HEUTE, "per E-Mail", self.buchhaltung)
        self.assertEqual((m.status, m.stb_name, m.freigabe_erfasst_von), ("FREIGEGEBEN", "StB Beispiel", self.buchhaltung))
        with self.assertRaises(UStFehler):
            S.neu_berechnen(m)
        m = S.abgeben(m, self.buchhaltung, transferticket="et123")
        self.assertEqual((m.status, m.pruefsummen_ok, m.transferticket, m.uebermittelt_am), ("ABGEGEBEN", True, "et123", HEUTE))
        root = ET.fromstring(m.xml_datei)
        sf = root.find(f".//{NS}Umsatzsteuervoranmeldung")
        self.assertEqual((sf.findtext(f"{NS}Jahr"), sf.findtext(f"{NS}Zeitraum"), sf.findtext(f"{NS}Steuernummer")),
                         ("2026", "11", "9181081508155"))
        self.assertEqual((sf.findtext(f"{NS}Kz81"), sf.findtext(f"{NS}Kz66"), sf.findtext(f"{NS}Kz83")),
                         ("1000", "95.00", "109.00"))
        self.assertIsNone(sf.find(f"{NS}Kz10"))
        self.assertEqual(root.findtext(f".//{NS}Testmerker"), "700000004")
        self.assertIn("81;", m.csv_datei)
        inhalt, name, typ = S.export_inhalt(m, "xml", self.buchhaltung)
        self.assertEqual((sha256(inhalt), name), (m.pruefsumme_xml, f"{m.dateiname}.xml"))
        manipuliert = UStMeldung.objects.get(pk=m.pk)
        manipuliert.csv_datei += "x"  # nur im Speicher – die Datenbank verhindert die Änderung per Trigger
        with self.assertRaises(UStFehler):
            S.export_inhalt(manipuliert, "csv", self.buchhaltung)
        aktionen = list(UStProtokoll.objects.filter(meldung=m).values_list("aktion", flat=True))
        for a in ("ERSTELLT", "FREIGEGEBEN", "ABGEGEBEN", "EXPORT"):
            self.assertIn(a, aktionen)
        with self.assertRaises(UStFehler):
            self.ustva()  # Original schon abgegeben → Korrektur nötig

    def test_korrekturmeldung_kz10(self):
        m = self.freigeben_und_abgeben(self.ustva())
        self.assertFalse(S.abweichung_seit_abgabe(m))
        self.buche(15, "NACH", [{"konto": "1400", "soll": "119"}, {"konto": "8400", "haben": "100", "steuerschluessel": "U19"}])
        self.assertTrue(S.abweichung_seit_abgabe(m))
        with self.assertRaises(UStFehler):
            S.korrektur_anlegen(m, "")
        k = S.korrektur_anlegen(m, "Nachbuchung Ausgangsrechnung", self.buchhaltung)
        self.assertEqual((k.korrektur_von, k.status, k.jahr, k.periode), (m, "ENTWURF", JAHR, MONAT))
        self.assertEqual(self.werte(k)["81"].wert, D("1100"))
        self.assertEqual(self.werte(k)["83"].wert, D("128.00"))
        with self.assertRaises(UStFehler):
            S.korrektur_anlegen(m, "zweite")  # offene Korrektur existiert
        k = self.freigeben_und_abgeben(k)
        sf = ET.fromstring(k.xml_datei).find(f".//{NS}Umsatzsteuervoranmeldung")
        self.assertEqual((sf.findtext(f"{NS}Kz10"), sf.findtext(f"{NS}Kz81")), ("1", "1100"))
        m.refresh_from_db()
        self.assertEqual(m.werte_pruefsumme, UStMeldung.objects.get(pk=m.pk).werte_pruefsumme)

    def test_aenderung_nach_freigabe_verhindert_abgabe(self):
        m = S.freigabe_dokumentieren(self.ustva(), "StB", HEUTE)
        self.buche(16, "NACH2", [{"konto": "1400", "soll": "107"}, {"konto": "8300", "haben": "100", "steuerschluessel": "U7"}])
        with self.assertRaises(UStFehler):
            S.abgeben(m)
        m = S.freigabe_zuruecknehmen(m, "Nachbuchung", self.buchhaltung)
        self.assertEqual((m.status, m.stb_name, m.stb_datum), ("ENTWURF", "", None))
        m = self.freigeben_und_abgeben(S.neu_berechnen(m))
        self.assertEqual(self.werte(m)["86"].wert, D("300"))

    def test_pruefung_fehler(self):
        e = UStEinstellung.laden()
        e.steuernummer = ""
        e.save()
        m = self.ustva()
        self.assertTrue(S.hat_fehler(S.pruefen(m)))
        with self.assertRaises(UStFehler):
            S.freigabe_dokumentieren(m, "StB", HEUTE)
        laufend = S.meldung_erzeugen(S.USTVA, JAHR, 12)
        texte = [p["text"] for p in S.pruefen(laufend)]
        self.assertTrue(any("endet erst" in t for t in texte))
        self.assertTrue(any("Nullmeldung" in t for t in texte))

    def test_entwurf_verwerfen_und_neu_berechnen(self):
        m = self.ustva()
        nummer = m.nummer
        self.assertEqual(self.ustva().pk, m.pk)  # vorhandener Entwurf wird neu berechnet
        S.verwerfen(m, self.buchhaltung)
        self.assertFalse(UStMeldung.objects.filter(nummer=nummer).exists())
        p = UStProtokoll.objects.get(aktion="VERWORFEN")
        self.assertEqual((p.meldung_id, p.meldung_nummer), (None, nummer))

    def test_gobd_trigger(self):
        if connection.vendor != "postgresql":
            self.skipTest("Trigger nur unter PostgreSQL")
        m = S.freigabe_dokumentieren(self.ustva(), "StB", HEUTE)
        q = UStMeldung.objects.filter(pk=m.pk)
        self.assertDbFehler(lambda: q.delete())
        self.assertDbFehler(lambda: q.update(summe_steuer=1))
        self.assertDbFehler(lambda: m.zeilen.update(wert=1))
        self.assertDbFehler(lambda: UStMeldezeile.objects.create(meldung=m, nr=99, wert=1))
        # Abgabe ohne passende Prüfsumme bzw. Dateien
        self.assertDbFehler(lambda: q.update(status="ABGEGEBEN", xml_datei="<x/>", csv_datei="a", pruefsumme_xml="0",
                                             pruefsumme_csv=sha256("a")))
        m = S.abgeben(m)
        self.assertDbFehler(lambda: q.update(transferticket="x"))
        self.assertDbFehler(lambda: q.update(status="ENTWURF"))
        self.assertDbFehler(lambda: q.delete())
        self.assertDbFehler(lambda: m.zeilen.all().delete())
        self.assertDbFehler(lambda: UStProtokoll.objects.filter(meldung=m).update(text="x"))
        self.assertDbFehler(lambda: UStProtokoll.objects.filter(meldung=m).delete())
        # Entwurf: Abgabe am Service vorbei (ohne Freigabe) blockiert
        e = S.meldung_erzeugen(S.ZM, JAHR, MONAT)
        xml, csv = S.export_xml(e), S.export_csv(e)
        self.assertDbFehler(lambda: UStMeldung.objects.filter(pk=e.pk).update(
            status="ABGEGEBEN", xml_datei=xml, csv_datei=csv, pruefsumme_xml=sha256(xml), pruefsumme_csv=sha256(csv)))


class OberflaecheUndRechteTests(Basis):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.szenario()

    def test_seiten_und_ablauf_ueber_oberflaeche(self):
        self.client.force_login(self.buchhaltung)
        for name in ("index", "meldungen", "meldung_neu", "zuordnungen", "protokoll", "einstellungen"):
            with self.subTest(name):
                self.assertEqual(self.client.get(reverse(f"ustva:{name}")).status_code, 200)
        r = self.client.post(reverse("ustva:meldung_neu"), {"art": "USTVA", "jahr": JAHR, "periode": MONAT})
        m = UStMeldung.objects.get(art="USTVA", jahr=JAHR, periode=MONAT)
        self.assertRedirects(r, reverse("ustva:meldung_detail", args=[m.pk]))
        url = reverse("ustva:meldung_detail", args=[m.pk])
        self.assertContains(self.client.get(url), "Freigabe durch den Steuerberater")
        self.client.post(url, {"aktion": "freigabe", "stb_name": "StB Beispiel", "stb_datum": "2026-12-10"})
        m.refresh_from_db()
        self.assertEqual(m.status, "FREIGEGEBEN")
        self.client.post(url, {"aktion": "abgeben", "transferticket": "tt-1"})
        m.refresh_from_db()
        self.assertEqual((m.status, m.transferticket), ("ABGEGEBEN", "tt-1"))
        r = self.client.get(reverse("ustva:download", args=[m.pk, "xml"]))
        self.assertEqual(sha256(r.content.decode()), m.pruefsumme_xml)
        r = self.client.post(url, {"aktion": "korrektur", "grund": "Test"})
        self.assertEqual(UStMeldung.objects.filter(korrektur_von=m).count(), 1)
        st = F.steuerschluessel("IGL")
        self.client.post(reverse("ustva:zuordnungen"), {"steuerschluessel": st.pk, "zm_art": "D", "oss_land": ""})
        self.assertEqual(Steuerzuordnung.objects.get(steuerschluessel=st).zm_art, "D")
        self.client.post(reverse("ustva:einstellungen"), {"steuernummer": "9181/0815/08155", "testmerker": "on"})
        self.assertEqual(UStEinstellung.laden().steuernummer, "9181081508155")

    def test_rechte(self):
        m = self.ustva()
        url = reverse("ustva:meldung_detail", args=[m.pk])
        for u in (self.vertrieb, self.leser, self.gast):
            self.client.force_login(u)
            with self.subTest(u.username):
                self.assertEqual(self.client.get(reverse("ustva:index")).status_code, 403)
                self.assertEqual(self.client.get(url).status_code, 403)
                api = APIClient()
                api.force_authenticate(u)
                self.assertEqual(api.get("/api/v1/ustva/meldungen/").status_code, 403)
        # Leitung: lesen + freigeben, aber nicht anlegen/verwerfen/Einstellungen
        self.client.force_login(self.leitung)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(reverse("ustva:meldung_neu")).status_code, 403)
        self.assertEqual(self.client.post(url, {"aktion": "verwerfen"}).status_code, 403)
        self.assertEqual(self.client.post(reverse("ustva:einstellungen"), {}).status_code, 403)
        self.client.post(url, {"aktion": "freigabe", "stb_name": "StB", "stb_datum": "2026-12-10"})
        m.refresh_from_db()
        self.assertEqual(m.status, "FREIGEGEBEN")

    def test_query_budget(self):
        for monat in range(1, 11):
            S.meldung_erzeugen(S.USTVA, JAHR, monat)
            S.meldung_erzeugen(S.ZM, JAHR, monat)
        m = self.ustva()
        api = APIClient()
        api.force_authenticate(self.buchhaltung)
        self.client.force_login(self.buchhaltung)
        for client, url in [(self.client, reverse("ustva:index")), (self.client, reverse("ustva:meldungen")),
                            (self.client, reverse("ustva:protokoll")), (self.client, reverse("ustva:zuordnungen")),
                            (self.client, reverse("ustva:meldung_detail", args=[m.pk])),
                            (api, "/api/v1/ustva/meldungen/"), (api, "/api/v1/ustva/zeilen/"),
                            (api, "/api/v1/ustva/protokoll/")]:
            with self.subTest(url), CaptureQueriesContext(connection) as ctx:
                self.assertEqual(client.get(url).status_code, 200)
            self.assertLessEqual(len(ctx), 15, url)


class ApiTests(Basis):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.szenario()

    def setUp(self):
        super().setUp()
        self.api = APIClient()
        self.api.force_authenticate(self.buchhaltung)

    def test_ablauf(self):
        r = self.api.post("/api/v1/ustva/meldungen/", {"art": "USTVA", "jahr": JAHR, "periode": MONAT}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        mid = r.json()["id"]
        self.assertEqual(r.json()["summe_steuer"], "109.00")
        zeilen = self.api.get("/api/v1/ustva/zeilen/", {"meldung": mid}).json()
        self.assertEqual(zeilen["count"], 11)
        self.assertEqual(zeilen["results"][0]["kennzahl"], "81")
        r = self.api.get(f"/api/v1/ustva/meldungen/{mid}/pruefung/")
        self.assertFalse(any(p["stufe"] == "FEHLER" for p in r.json()))
        self.assertEqual(self.api.post(f"/api/v1/ustva/meldungen/{mid}/abgeben/", {}, format="json").status_code, 409)
        r = self.api.post(f"/api/v1/ustva/meldungen/{mid}/freigabe/", {"stb_name": "StB", "stb_datum": "2026-12-11"},
                          format="json")
        self.assertEqual((r.status_code, r.json()["status"]), (200, "FREIGEGEBEN"), r.content)
        self.assertEqual(self.api.post(f"/api/v1/ustva/meldungen/{mid}/freigabe/", {}, format="json").status_code, 400)
        r = self.api.post(f"/api/v1/ustva/meldungen/{mid}/abgeben/", {"transferticket": "abc"}, format="json")
        self.assertEqual((r.status_code, r.json()["status"], r.json()["pruefsummen_ok"]), (200, "ABGEGEBEN", True))
        r = self.api.get(f"/api/v1/ustva/meldungen/{mid}/xml/")
        self.assertEqual(sha256(r.content.decode("utf-8")), UStMeldung.objects.get(pk=mid).pruefsumme_xml)
        self.assertEqual(self.api.delete(f"/api/v1/ustva/meldungen/{mid}/").status_code, 409)
        r = self.api.post(f"/api/v1/ustva/meldungen/{mid}/korrektur/", {"grund": "Nachbuchung"}, format="json")
        self.assertEqual((r.status_code, r.json()["korrektur_von"]), (201, mid))
        self.assertEqual(self.api.delete(f"/api/v1/ustva/meldungen/{r.json()['id']}/").status_code, 204)
        r = self.api.get("/api/v1/ustva/meldungen/", {"status": "ABGEGEBEN", "art": "USTVA"})
        self.assertEqual(r.json()["count"], 1)
        self.assertEqual(self.api.get("/api/v1/ustva/meldungen/", {"status": "X"}).status_code, 400)
        self.assertGreater(self.api.get("/api/v1/ustva/protokoll/", {"meldung": mid}).json()["count"], 3)
        self.assertEqual(self.api.post("/api/v1/ustva/meldungen/", {"art": "OSS", "jahr": JAHR, "periode": 4},
                                       format="json").status_code, 409)

    def test_leitung_darf_nicht_anlegen(self):
        api = APIClient()
        api.force_authenticate(self.leitung)
        self.assertEqual(api.get("/api/v1/ustva/meldungen/").status_code, 200)
        self.assertEqual(api.post("/api/v1/ustva/meldungen/", {"art": "ZM", "jahr": JAHR, "periode": MONAT},
                                  format="json").status_code, 403)
