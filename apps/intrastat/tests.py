"""Tests Intrastat-Meldungen (P5 C2): Erfassung, Aggregation, Schwellen, Plausibilität, Export, GoBD, Rechte, API.

Die Beispieldateien unter ``docs/beispiele/intrastat_*`` stammen aus dem festen Szenario ``Szenario``; nach einer
gewollten Formatänderung mit ``INTRASTAT_BEISPIEL_SCHREIBEN=1 python manage.py test apps.intrastat`` neu erzeugen.
"""
import os
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Mandant
from apps.einkauf import services as ek
from apps.einkauf.tests import bestellung_anlegen
from apps.lager.models import Lagerort
from apps.stammdaten.models import Adresse, Artikel, Geschaeftspartner
from apps.vertrieb import services as VS
from apps.vertrieb.models import AuftragPosition, Lieferung
from apps.wareneingang import services as WE
from apps.wareneingang.models import WEPosition

from . import services as S
from .models import IntrastatEinstellung, IntrastatFehler, Intrastatmeldung, Intrastatposition, runden, sha256

D = Decimal
JAHR, MONAT = 2026, 11  # Bezugsmonat der Szenarien (liegt in der Vergangenheit)
ZEITPUNKT = timezone.make_aware(datetime(2026, 12, 3, 9, 30, 0))
BEISPIELE = Path(settings.BASE_DIR) / "docs" / "beispiele"


class Szenario(TestCase):
    """Demodaten + französischer Lieferant, österreichische Lieferungen, feste Einstellungen und Mandantendaten."""

    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        U = get_user_model()
        cls.admin, cls.einkauf, cls.gast, cls.vertrieb, cls.lager, cls.buchhaltung = (
            U.objects.get(username=n) for n in ("admin", "einkauf", "gast", "vertrieb", "lager", "buchhaltung"))
        Mandant.objects.filter(pk=Mandant.aktuell().pk).update(
            name="Musterwerk GmbH", strasse="Industriestraße 12", plz="70565", ort="Stuttgart",
            telefon="+49 711 123456-0", email="info@musterwerk.example")
        e = IntrastatEinstellung.laden()
        e.bundesland_finanzamt, e.steuernummer, e.unterscheidungsnummer = "08", "9381508158", "000"
        e.region, e.ansprechpartner, e.telefon, e.email = "08", "Erika Muster", "", ""
        e.schwelle_eingang = e.schwelle_versendung = D("1000")
        e.save()
        A = Artikel.objects
        A.filter(artikelnummer="R-1010").update(zolltarifnummer="7228 5020", ursprungsland="FR",
                                                nettogewicht_kg=D("2.466"), gewicht_kg=D("2.466"))
        A.filter(artikelnummer="R-1020").update(zolltarifnummer="73181558", ursprungsland="IT",
                                                nettogewicht_kg=None, gewicht_kg=D("0.012"))
        A.filter(artikelnummer="F-5000").update(zolltarifnummer="73269098", ursprungsland="DE",
                                                nettogewicht_kg=D("2.1"))
        A.filter(artikelnummer="F-5010").update(zolltarifnummer="85015220", ursprungsland="CN",
                                                nettogewicht_kg=D("10.75"))
        schmidt = Geschaeftspartner.objects.get(name="Stahlhandel Schmidt GmbH")
        cls.lyon = Geschaeftspartner.objects.create(name="Aciers de Lyon SA", ist_lieferant=True,
                                                    ust_id="FR40303265045",
                                                    zahlungsbedingung=schmidt.zahlungsbedingung)
        Adresse.objects.create(partner=cls.lyon, typ="HAUPT", strasse="12 Rue de la Forge", plz="69007",
                               ort="Lyon", land="FR")
        cls.mueller = Geschaeftspartner.objects.get(name="Müller Maschinenbau GmbH")
        Geschaeftspartner.objects.filter(pk=cls.mueller.pk).update(ust_id="ATU 1234 5678")
        cls.we_ort, cls.fl = Lagerort.objects.get(code="WE"), Lagerort.objects.get(code="FL")
        cls.f5000, cls.f5010 = A.get(artikelnummer="F-5000"), A.get(artikelnummer="F-5010")

        # Eingang November: 2 Wareneingänge (Rundstahl zweimal → eine Position, Schrauben eigene Position)
        b = ek.freigeben(bestellung_anlegen(cls.lyon, [("R-1010", "100", "5.00"), ("R-1020", "1000", "0.08")]),
                         cls.einkauf)
        bp1, bp2 = b.positionen.order_by("position")
        WE.buchen(b, [dict(bestellposition=bp1, menge="60", chargennummer="C-1"),
                      dict(bestellposition=bp2, menge="1000")], lieferschein_nr="LS-F1", lagerort=cls.we_ort,
                  benutzer=cls.lager, datum=date(JAHR, MONAT, 5))
        WE.buchen(b, [dict(bestellposition=bp1, menge="40", chargennummer="C-2")], lieferschein_nr="LS-F2",
                  lagerort=cls.we_ort, benutzer=cls.lager, datum=date(JAHR, MONAT, 19))
        # Versendung November: 2 Lieferungen nach AT, eine nach DE (nicht meldepflichtig)
        cls.lieferung([(cls.f5000, 10, "125.00", 0), (cls.f5010, 2, "890.00", 10)], "AT", date(JAHR, MONAT, 10))
        cls.lieferung([(cls.f5000, 5, "125.00", 0)], "AT", date(JAHR, MONAT, 24))
        cls.lieferung([(cls.f5000, 3, "125.00", 0)], "DE", date(JAHR, MONAT, 12))

    @classmethod
    def lieferung(cls, positionen, land, datum):
        a = VS.auftrag_anlegen(cls.mueller, [{"artikel": art, "menge": m, "einzelpreis": D(p), "rabatt_prozent": D(r)}
                                             for art, m, p, r in positionen], cls.vertrieb)
        a = VS.auftrag_bestaetigen(a, cls.vertrieb)
        lf = VS.warenausgang_buchen(VS.lieferung_anlegen(a, benutzer=cls.lager, lagerort=cls.fl), cls.lager)
        Lieferung.objects.filter(pk=lf.pk).update(land=land, lieferdatum=datum)
        return lf

    def meldung(self, richtung=S.VERSENDUNG, jahr=JAHR, monat=MONAT):
        return S.meldung_erzeugen(richtung, jahr, monat, self.buchhaltung)

    def assertDbFehler(self, funktion):
        with self.assertRaises(DatabaseError), transaction.atomic():
            funktion()


class HilfsTests(TestCase):
    def test_runden_und_frist(self):
        self.assertEqual([runden(x) for x in (D("0"), D("0.2"), D("1.49"), D("1.5"), D("-3"), None)], [0, 1, 1, 2, 0, 0])
        self.assertEqual(S.abgabefrist(2026, 11), date(2026, 12, 14))
        self.assertEqual(S.abgabefrist(2026, 12), date(2027, 1, 14))
        self.assertEqual(S.kn8("7228 50.20-90"), "72285020")

    def test_melder_id(self):
        e = IntrastatEinstellung(bundesland_finanzamt="08", steuernummer="9381508158", unterscheidungsnummer="001")
        self.assertEqual(e.melder_id, "0893815081580001")
        self.assertTrue(e.melder_id_gueltig)
        self.assertFalse(IntrastatEinstellung().melder_id_gueltig)


class ErfassungTests(Szenario):
    def test_eingang_aggregiert_je_warennummer_und_land(self):
        m = self.meldung(S.EINGANG)
        pos = list(m.positionen.order_by("nr"))
        self.assertEqual([(p.warennummer, p.partnerland, p.ursprungsland, p.anzahl_quellen) for p in pos],
                         [("72285020", "FR", "FR", 2), ("73181558", "FR", "IT", 1)])
        self.assertEqual((pos[0].masse_kg, pos[0].rechnungsbetrag), (D("246.600"), D("500.00")))
        self.assertEqual((pos[1].masse_kg, pos[1].rechnungsbetrag), (D("12.000"), D("80.00")))
        self.assertEqual((pos[0].region, pos[0].art_des_geschaefts, pos[0].verkehrszweig), ("08", "11", "3"))
        self.assertEqual((m.anzahl_positionen, m.summe_rechnungsbetrag, m.quellen.count()), (2, D("580.00"), 3))
        self.assertTrue(m.nummer.startswith("INTRA-"))
        # Bruttogewicht ersatzweise → Hinweis als Warnung
        self.assertIn("Bruttogewicht", " ".join(e["text"] for e in S.pruefen(m)))

    def test_versendung_aggregiert_region_99_und_deutschland_ausgeschlossen(self):
        m = self.meldung()
        pos = list(m.positionen.order_by("nr"))
        self.assertEqual([(p.warennummer, p.partnerland, p.region, p.partner_ust_id, p.anzahl_quellen) for p in pos],
                         [("73269098", "AT", "08", "ATU12345678", 2), ("85015220", "AT", "99", "ATU12345678", 1)])
        self.assertEqual((pos[0].masse_kg, pos[0].rechnungsbetrag), (D("31.500"), D("1875.00")))
        self.assertEqual((pos[1].masse_kg, pos[1].rechnungsbetrag), (D("21.500"), D("1602.00")))
        self.assertEqual((pos[0].masse_gerundet, pos[1].masse_gerundet), (32, 22))

    def test_zurueckgesendet_und_entwurf_neu_erfassen(self):
        m = self.meldung(S.EINGANG)
        WEPosition.objects.filter(artikel__artikelnummer="R-1020").update(zuruckgesendet=True)
        m2 = self.meldung(S.EINGANG)
        self.assertEqual(m2.pk, m.pk)
        self.assertEqual(list(m2.positionen.values_list("warennummer", flat=True)), ["72285020"])
        self.assertEqual(Intrastatmeldung.objects.count(), 1)

    def test_leerer_monat_und_zukunft(self):
        m = self.meldung(S.EINGANG, JAHR, 9)
        self.assertEqual(m.anzahl_positionen, 0)
        self.assertTrue(S.hat_fehler(S.pruefen(m)))
        t = S.heute()
        with self.assertRaises(IntrastatFehler):
            self.meldung(S.EINGANG, t.year + 1, 1)
        with self.assertRaises(IntrastatFehler):
            self.meldung("UNSINN")


class SchwellenTests(Szenario):
    def test_laufendes_jahr_ab_monat(self):
        s = {x["richtung"]: x for x in S.schwellenpruefung(JAHR)}
        self.assertEqual(s[S.VERSENDUNG]["pflicht_ab"], MONAT)
        self.assertIn("November", s[S.VERSENDUNG]["grund"])
        self.assertEqual(s[S.VERSENDUNG]["vorjahr"], D(0))
        self.assertTrue(S.meldepflichtig(S.VERSENDUNG, JAHR, 11))
        self.assertFalse(S.meldepflichtig(S.VERSENDUNG, JAHR, 10))
        # Eingang 580 € < 1.000 € → nicht meldepflichtig, im Folgejahr auch nicht
        self.assertIsNone(s[S.EINGANG]["pflicht_ab"])

    def test_vorjahr_und_erzwungen(self):
        s = {x["richtung"]: x for x in S.schwellenpruefung(JAHR + 1)}
        self.assertEqual((s[S.VERSENDUNG]["pflicht_ab"], s[S.VERSENDUNG]["vorjahr"]), (1, D("3477.00")))
        self.assertIn("Vorjahr", s[S.VERSENDUNG]["grund"])
        self.assertIsNone(s[S.EINGANG]["pflicht_ab"])
        IntrastatEinstellung.objects.update(pflicht_eingang=True)
        self.assertEqual(S.schwellenpruefung(JAHR + 1)[0]["pflicht_ab"], 1)
        IntrastatEinstellung.objects.update(pflicht_eingang=False, schwelle_versendung=D("5000"))
        self.assertIsNone(S.schwellenpruefung(JAHR)[1]["pflicht_ab"])

    def test_warnung_ohne_meldepflicht(self):
        texte = [e["text"] for e in S.pruefen(self.meldung(S.EINGANG))]
        self.assertTrue(any("keine Meldepflicht" in t for t in texte))


class PlausiTests(Szenario):
    def test_sauber_nur_warnungen(self):
        self.assertFalse(S.hat_fehler(S.pruefen(self.meldung())))

    def test_fehler(self):
        m = self.meldung()
        p1, p2 = m.positionen.order_by("nr")
        Intrastatposition.objects.filter(pk=p1.pk).update(partner_ust_id="", warennummer="7326")
        Intrastatposition.objects.filter(pk=p2.pk).update(partner_ust_id="FR123", ursprungsland="", masse_kg=0)
        IntrastatEinstellung.objects.update(steuernummer="")
        erg = S.pruefen(m)
        fehler = {(e["nr"], e["text"].split(" ")[0]) for e in erg if e["stufe"] == S.FEHLER}
        self.assertIn((None, "Melder-ID"), fehler)
        self.assertIn((1, "USt-IdNr."), fehler)
        self.assertIn((1, "Warennummer"), fehler)
        self.assertIn((2, "Ursprungsland"), fehler)
        self.assertIn((2, "Eigenmasse"), fehler)
        self.assertTrue(any(e["stufe"] == S.WARNUNG and "passt nicht" in e["text"] for e in erg))
        with self.assertRaisesMessage(IntrastatFehler, "Plausibilitätsprüfung"):
            S.abschliessen(m, self.buchhaltung)

    def test_region_99_im_eingang_und_qv(self):
        m = self.meldung(S.EINGANG)
        Intrastatposition.objects.filter(meldung=m, nr=1).update(region="99")
        self.assertIn("Bundesland 99", " ".join(e["text"] for e in S.pruefen(m)))
        v = self.meldung()
        Intrastatposition.objects.filter(meldung=v).update(partner_ust_id="QV999999999999")
        self.assertFalse(any("USt-IdNr" in e["text"] for e in S.pruefen(v)))


class ExportTests(Szenario):
    def vergleichen(self, name, inhalt):
        datei = BEISPIELE / name
        if os.environ.get("INTRASTAT_BEISPIEL_SCHREIBEN"):
            datei.parent.mkdir(parents=True, exist_ok=True)
            datei.write_bytes(inhalt.encode("utf-8"))
        self.assertEqual(inhalt, datei.read_bytes().decode("utf-8"), f"Abweichung zur Beispieldatei {name}")

    def test_beispieldateien(self):
        v = S.abschliessen(self.meldung(), self.buchhaltung, ZEITPUNKT)
        self.vergleichen("intrastat_versendung.xml", v.xml_datei)
        self.vergleichen("intrastat_versendung.csv", v.csv_datei)
        IntrastatEinstellung.objects.update(pflicht_eingang=True)
        e = S.abschliessen(self.meldung(S.EINGANG), self.buchhaltung, ZEITPUNKT)
        self.vergleichen("intrastat_eingang.xml", e.xml_datei)
        self.vergleichen("intrastat_eingang.csv", e.csv_datei)
        self.assertEqual(v.dateiname, "INTRA-202611-20261203-0930")

    def test_xml_struktur(self):
        import xml.etree.ElementTree as ET
        root = ET.fromstring(S.xml_export(self.meldung(), ZEITPUNKT).encode("utf-8"))
        env = root.find("Envelope")
        self.assertEqual([c.tag for c in env], ["envelopeId", "DateTime", "Party", "Party", "testIndicator",
                                                "softwareUsed", "Declaration"])
        dec = env.find("Declaration")
        self.assertEqual((dec.findtext("referencePeriod"), dec.findtext("flowCode"), dec.findtext("PSIId")),
                         ("2026-11", "D", "0893815081580000"))
        self.assertEqual((dec.findtext("totalNetMass"), dec.findtext("totalInvoicedAmount")), ("54", "3477"))
        items = dec.findall("Item")
        self.assertEqual([i.findtext("regionCode") for i in items], ["08", "99"])
        self.assertEqual(items[1].findtext("countryOfOriginCode"), "CN")
        self.assertEqual(items[0].findtext("partnerId"), "ATU12345678")
        self.assertEqual(items[0].find("NatureOfTransaction").findtext("natureOfTransactionACode"), "1")

    def test_csv_spalten(self):
        zeilen = S.csv_export(self.meldung()).split("\r\n")
        self.assertEqual(zeilen[0].split(";"), S.CSV_SPALTEN)
        self.assertEqual(zeilen[1].split(";")[:5], ["D", "2026-11", "73269098", "Lagerbock LB-200", "AT"])
        self.assertEqual(len(zeilen), 4)  # Kopf, 2 Positionen, abschließender Zeilenumbruch

    def test_entwurf_vorschau(self):
        inhalt, name, typ = S.export_inhalt(self.meldung(), "csv")
        self.assertTrue(name.startswith("ENTWURF-INTRA-202611-"))
        self.assertIn("text/csv", typ)
        with self.assertRaises(IntrastatFehler):
            S.export_inhalt(self.meldung(), "pdf")


class GobdTests(Szenario):
    def test_abschluss_pruefsumme_und_trigger(self):
        m = S.abschliessen(self.meldung(), self.buchhaltung, ZEITPUNKT)
        m.refresh_from_db()
        self.assertEqual((m.status, m.pruefsumme_xml), ("ABGESCHLOSSEN", sha256(m.xml_datei)))
        self.assertTrue(m.pruefsummen_ok)
        qs = Intrastatmeldung.objects.filter(pk=m.pk)
        self.assertDbFehler(lambda: qs.update(xml_datei="manipuliert"))
        self.assertDbFehler(lambda: qs.update(status="ENTWURF"))
        self.assertDbFehler(lambda: qs.delete())
        self.assertDbFehler(lambda: Intrastatposition.objects.filter(meldung=m).update(masse_kg=1))
        self.assertDbFehler(lambda: Intrastatposition.objects.filter(meldung=m).delete())
        self.assertDbFehler(lambda: m.quellen.all().delete())
        for f in (lambda: S.aktualisieren(m), lambda: S.verwerfen(m), lambda: S.abschliessen(m),
                  lambda: S.position_aendern(m.positionen.first(), {"masse_kg": D(1)}), lambda: self.meldung()):
            with self.assertRaises(IntrastatFehler):
                f()

    def test_trigger_prueft_pruefsumme_beim_abschluss(self):
        m = self.meldung()
        qs = Intrastatmeldung.objects.filter(pk=m.pk)
        self.assertDbFehler(lambda: qs.update(status="ABGESCHLOSSEN"))
        self.assertDbFehler(lambda: qs.update(status="ABGESCHLOSSEN", xml_datei="<a/>", csv_datei="x",
                                              pruefsumme_xml="0" * 64, pruefsumme_csv=sha256("x")))

    def test_monat_nicht_vorbei(self):
        t = S.heute()
        m = self.meldung(S.VERSENDUNG, t.year, t.month)
        with self.assertRaisesMessage(IntrastatFehler, "nicht abgelaufen"):
            S.abschliessen(m)

    def test_berichtigung(self):
        orig = S.abschliessen(self.meldung(), self.buchhaltung, ZEITPUNKT)
        with self.assertRaises(IntrastatFehler):
            S.berichtigung_anlegen(orig, "  ")
        AuftragPosition.objects.filter(artikel=self.f5010).update(einzelpreis=D("900.00"))
        b = S.berichtigung_anlegen(orig, "Preis F-5010 korrigiert", self.buchhaltung)
        self.assertEqual((b.art, b.berichtigt_id, b.status), ("BERICHTIGUNG", orig.pk, "ENTWURF"))
        self.assertEqual(b.positionen.get(nr=2).rechnungsbetrag, D("1620.00"))
        with self.assertRaisesMessage(IntrastatFehler, "bereits den Entwurf"):
            S.berichtigung_anlegen(orig, "nochmal")
        with self.assertRaises(IntrastatFehler):
            S.berichtigung_anlegen(b, "Entwurf")
        S.abschliessen(b, self.buchhaltung)
        orig.refresh_from_db()
        self.assertTrue(orig.pruefsummen_ok)
        self.assertEqual(orig.positionen.get(nr=2).rechnungsbetrag, D("1602.00"))

    def test_position_korrigieren_und_entfernen(self):
        m = self.meldung()
        p1, p2 = m.positionen.order_by("nr")
        S.position_aendern(p2, {"warennummer": "8501 5220 90", "masse_kg": D("30"), "ursprungsland": "cn"})
        p2.refresh_from_db()
        self.assertEqual((p2.warennummer, p2.ursprungsland, p2.manuell_geaendert), ("85015220", "CN", True))
        S.position_entfernen(p1)
        m.refresh_from_db()
        self.assertEqual((m.anzahl_positionen, m.summe_masse_kg), (1, D("30")))
        self.assertEqual(list(m.positionen.values_list("nr", flat=True)), [1])


class OberflaecheTests(Szenario):
    def setUp(self):
        self.client.force_login(self.buchhaltung)

    def test_seiten(self):
        m = self.meldung()
        p = m.positionen.first()
        for url in [reverse("intrastat:index"), reverse("intrastat:index") + "?jahr=2025",
                    reverse("intrastat:meldungen"), reverse("intrastat:meldungen") + "?richtung=VERSENDUNG&jahr=2026",
                    reverse("intrastat:meldung_neu"), reverse("intrastat:meldung_detail", args=[m.pk]),
                    reverse("intrastat:position", args=[p.pk]), reverse("intrastat:einstellungen"),
                    reverse("core:hilfe_artikel", args=["intrastat"])]:
            with self.subTest(url):
                self.assertEqual(self.client.get(url).status_code, 200)
        r = self.client.get(reverse("intrastat:index"))
        self.assertContains(r, "Schwelle")
        r = self.client.get(reverse("intrastat:download", args=[m.pk, "xml"]))
        self.assertEqual(r.status_code, 200)
        self.assertIn("ENTWURF-INTRA-202611", r["Content-Disposition"])
        self.assertEqual(self.client.get(reverse("intrastat:download", args=[m.pk, "pdf"])).status_code, 404)

    def test_ablauf(self):
        r = self.client.post(reverse("intrastat:meldung_neu"), {"richtung": "VERSENDUNG", "jahr": JAHR, "monat": MONAT})
        m = Intrastatmeldung.objects.get()
        self.assertRedirects(r, reverse("intrastat:meldung_detail", args=[m.pk]))
        p = m.positionen.get(nr=2)
        daten = {f: getattr(p, f) if getattr(p, f) is not None else "" for f in S.POSITION_FELDER}
        daten.update(masse_kg="22,000", rechnungsbetrag="1602,00")
        r = self.client.post(reverse("intrastat:position", args=[p.pk]), daten)
        self.assertRedirects(r, reverse("intrastat:meldung_detail", args=[m.pk]))
        p.refresh_from_db()
        self.assertEqual((p.masse_kg, p.manuell_geaendert), (D("22.000"), True))
        url = reverse("intrastat:meldung_detail", args=[m.pk])
        self.client.post(url, {"aktion": "abschliessen"})
        m.refresh_from_db()
        self.assertEqual(m.status, "ABGESCHLOSSEN")
        r = self.client.get(reverse("intrastat:download", args=[m.pk, "csv"]))
        self.assertEqual(r.content.decode("utf-8"), m.csv_datei)
        r = self.client.post(url, {"aktion": "berichtigen", "grund": "Gewicht korrigiert"})
        b = Intrastatmeldung.objects.get(art="BERICHTIGUNG")
        self.assertRedirects(r, reverse("intrastat:meldung_detail", args=[b.pk]))
        r = self.client.post(reverse("intrastat:meldung_detail", args=[b.pk]), {"aktion": "verwerfen"})
        self.assertFalse(Intrastatmeldung.objects.filter(pk=b.pk).exists())
        r = self.client.post(url, {"aktion": "verwerfen"}, follow=True)
        self.assertContains(r, "GoBD")

    def test_einstellungen_speichern(self):
        e = IntrastatEinstellung.laden()
        daten = {f: getattr(e, f) for f in ("bundesland_finanzamt", "steuernummer", "unterscheidungsnummer",
                                            "region", "art_des_geschaefts", "verkehrszweig", "ansprechpartner",
                                            "telefon", "email")}
        daten.update(schwelle_eingang="3000000,00", schwelle_versendung="1000000,00", unterscheidungsnummer="002")
        r = self.client.post(reverse("intrastat:einstellungen"), daten)
        self.assertRedirects(r, reverse("intrastat:einstellungen"))
        e.refresh_from_db()
        self.assertEqual((e.unterscheidungsnummer, e.testmeldung, e.geaendert_von), ("002", False, self.buchhaltung))

    def test_rechte(self):
        m = self.meldung()
        self.client.force_login(self.gast)
        self.assertEqual(self.client.get(reverse("intrastat:index")).status_code, 200)
        self.assertEqual(self.client.get(reverse("intrastat:meldung_neu")).status_code, 403)
        self.client.force_login(self.einkauf)
        self.assertEqual(self.client.get(reverse("intrastat:meldungen")).status_code, 200)
        self.assertEqual(self.client.post(reverse("intrastat:meldung_neu"),
                                          {"richtung": "EINGANG", "jahr": JAHR, "monat": MONAT}).status_code, 403)
        url = reverse("intrastat:meldung_detail", args=[m.pk])
        self.assertEqual(self.client.post(url, {"aktion": "abschliessen"}).status_code, 403)
        self.assertEqual(self.client.post(reverse("intrastat:einstellungen"), {}).status_code, 403)
        self.assertEqual(self.client.get(reverse("intrastat:position", args=[m.positionen.first().pk])).status_code,
                         403)
        m.refresh_from_db()
        self.assertEqual(m.status, "ENTWURF")

    def test_query_budget(self):
        for monat in range(1, 11):
            S.meldung_erzeugen(S.EINGANG, JAHR, monat)
            S.meldung_erzeugen(S.VERSENDUNG, JAHR, monat)
        m = self.meldung()
        api = APIClient()
        api.force_authenticate(self.buchhaltung)
        for client, url in [(self.client, reverse("intrastat:index")), (self.client, reverse("intrastat:meldungen")),
                            (self.client, reverse("intrastat:meldung_detail", args=[m.pk])),
                            (api, "/api/v1/intrastat/meldungen/"), (api, "/api/v1/intrastat/positionen/"),
                            (api, "/api/v1/intrastat/meldungen/schwellen/")]:
            with self.subTest(url), CaptureQueriesContext(connection) as ctx:
                self.assertEqual(client.get(url).status_code, 200)
            self.assertLessEqual(len(ctx), 15, url)


class ApiTests(Szenario):
    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(self.buchhaltung)

    def test_ablauf(self):
        r = self.api.post("/api/v1/intrastat/meldungen/", {"richtung": "VERSENDUNG", "jahr": JAHR, "monat": MONAT},
                          format="json")
        self.assertEqual(r.status_code, 201, r.content)
        mid = r.json()["id"]
        self.assertEqual((r.json()["anzahl_positionen"], r.json()["summe_rechnungsbetrag"]), (2, "3477.00"))
        pos = self.api.get("/api/v1/intrastat/positionen/", {"meldung": mid}).json()["results"]
        self.assertEqual([p["warennummer"] for p in pos], ["73269098", "85015220"])
        r = self.api.patch(f"/api/v1/intrastat/positionen/{pos[0]['id']}/", {"verkehrszweig": "2"}, format="json")
        self.assertEqual((r.status_code, r.json()["verkehrszweig"]), (200, "2"), r.content)
        r = self.api.patch(f"/api/v1/intrastat/positionen/{pos[0]['id']}/", {"partnerland": "DE"}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.api.get(f"/api/v1/intrastat/meldungen/{mid}/pruefung/")
        self.assertFalse(any(e["stufe"] == "FEHLER" for e in r.json()))
        r = self.api.post(f"/api/v1/intrastat/meldungen/{mid}/abschliessen/")
        self.assertEqual((r.status_code, r.json()["status"], r.json()["pruefsummen_ok"]), (200, "ABGESCHLOSSEN", True))
        r = self.api.get(f"/api/v1/intrastat/meldungen/{mid}/xml/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(sha256(r.content.decode("utf-8")), Intrastatmeldung.objects.get(pk=mid).pruefsumme_xml)
        self.assertEqual(self.api.post(f"/api/v1/intrastat/meldungen/{mid}/abschliessen/").status_code, 409)
        self.assertEqual(self.api.delete(f"/api/v1/intrastat/meldungen/{mid}/").status_code, 409)
        r = self.api.patch(f"/api/v1/intrastat/positionen/{pos[0]['id']}/", {"verkehrszweig": "3"}, format="json")
        self.assertEqual(r.status_code, 409)
        r = self.api.post(f"/api/v1/intrastat/meldungen/{mid}/berichtigen/", {"grund": "Test"}, format="json")
        self.assertEqual((r.status_code, r.json()["art"], r.json()["berichtigt"]), (201, "BERICHTIGUNG", mid))
        self.assertEqual(self.api.delete(f"/api/v1/intrastat/meldungen/{r.json()['id']}/").status_code, 204)
        r = self.api.get("/api/v1/intrastat/meldungen/", {"status": "ABGESCHLOSSEN", "jahr": JAHR})
        self.assertEqual(r.json()["count"], 1)
        r = self.api.get("/api/v1/intrastat/meldungen/schwellen/", {"jahr": JAHR})
        self.assertEqual(r.json()[1]["pflicht_ab"], MONAT)
        self.assertEqual(self.api.get("/api/v1/intrastat/meldungen/schwellen/", {"jahr": "x"}).status_code, 400)
        self.assertEqual(self.api.post("/api/v1/intrastat/meldungen/", {"richtung": "EINGANG", "jahr": JAHR + 5,
                                                                         "monat": 1}, format="json").status_code, 409)

    def test_rechte(self):
        m = self.meldung()
        for name in ("gast", "einkauf", "vertrieb"):
            api = APIClient()
            api.force_authenticate(get_user_model().objects.get(username=name))
            with self.subTest(name):
                self.assertEqual(api.get("/api/v1/intrastat/meldungen/").status_code, 200)
                self.assertEqual(api.post("/api/v1/intrastat/meldungen/", {"richtung": "EINGANG", "jahr": JAHR,
                                                                            "monat": MONAT}, format="json").status_code,
                                 403)
                self.assertEqual(api.post(f"/api/v1/intrastat/meldungen/{m.pk}/abschliessen/").status_code, 403)
