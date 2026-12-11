"""Tests Zoll-Stammdaten & Einfuhr-Referenzkalkulation (P5 C1)."""
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient

from apps.einkauf.models import Bestellung
from apps.stammdaten.models import Artikel, laendercode_pruefen, zolltarifnummer_normalisieren, zolltarifnummer_pruefen

from . import services as S
from .models import Einfuhrkalkulation, ZollFehler, Zollsatz

D = Decimal
HEUTE = S.heute()
GESTERN = HEUTE - timedelta(days=1)
A = Einfuhrkalkulation.Aufteilung


def pos(menge, wert, nummer="84818081", land="CN", **kw):
    return S.PosEingabe(bezeichnung=kw.pop("bezeichnung", "Ventil"), menge=D(menge), warenwert=D(wert),
                        warennummer=nummer, ursprungsland=land, **kw)


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        U = get_user_model()
        cls.admin, cls.einkauf, cls.gast = (U.objects.get(username=n) for n in ("admin", "einkauf", "gast"))
        cls.f5000 = Artikel.objects.get(artikelnummer="F-5000")

    def satz(self, nummer="84818081", land="", zoll="2.2", ab=date(2026, 1, 1), **kw):
        return Zollsatz.objects.create(warennummer=nummer, ursprungsland=land, drittlandszollsatz=D(zoll),
                                       gueltig_ab=ab, **kw)


class FormatTests(TestCase):
    def test_zolltarifnummer(self):
        for gut in ("84818081", "8481808190", "8481 80 81", "8481.80.81", "8481-8081-90", ""):
            zolltarifnummer_pruefen(gut)
        for falsch in ("8481808", "848180819", "84818081901", "8481808A", "ABCDEFGH"):
            with self.subTest(falsch), self.assertRaises(ValidationError):
                zolltarifnummer_pruefen(falsch)
        self.assertEqual(zolltarifnummer_normalisieren(" 8481 80.81-90 "), "8481808190")

    def test_laendercode(self):
        laendercode_pruefen("CN")
        laendercode_pruefen("us")
        for falsch in ("CHN", "C", "1N"):
            with self.subTest(falsch), self.assertRaises(ValidationError):
                laendercode_pruefen(falsch)


class ArtikelTests(Basis):
    def test_artikel_zollfelder(self):
        a = self.f5000
        a.zolltarifnummer, a.ursprungsland, a.praeferenzberechtigt = "8481 80 81", "cn", True
        a.gewicht_kg, a.nettogewicht_kg = D("2.5"), D("2.0")
        a.full_clean()
        a.save()
        a.refresh_from_db()
        self.assertEqual((a.zolltarifnummer, a.ursprungsland), ("84818081", "CN"))
        a.nettogewicht_kg = D("3")
        with self.assertRaises(ValidationError):
            a.full_clean()
        a.nettogewicht_kg, a.zolltarifnummer = D("2"), "1234567"
        with self.assertRaises(ValidationError) as ctx:
            a.full_clean()
        self.assertIn("zolltarifnummer", ctx.exception.message_dict)


class SatzfindungTests(Basis):
    def test_praefix_land_stichtag(self):
        kapitel = self.satz("8481", zoll="1.7")
        erga = self.satz("84818081", zoll="2.2")
        china = self.satz("84818081", land="CN", zoll="5")
        self.assertEqual(S.satz_finden("84818081", "CN"), china)
        self.assertEqual(S.satz_finden("8481808190", "US"), erga)
        self.assertEqual(S.satz_finden("84819000", "US"), kapitel)
        self.assertIsNone(S.satz_finden("85171200", "CN"))
        self.assertIsNone(S.satz_finden("84818081", "CN", date(2025, 12, 31)))
        with self.assertNumQueries(1):
            S.satz_finden("84818081", "CN")

    def test_juengster_satz_zum_stichtag(self):
        alt = self.satz(ab=date(2026, 1, 1), gueltig_bis=date(2026, 6, 30))
        neu = self.satz(zoll="3", ab=date(2026, 7, 1))
        self.assertEqual(S.satz_finden("84818081", "CN", date(2026, 3, 1)), alt)
        self.assertEqual(S.satz_finden("84818081", "CN", date(2026, 7, 1)), neu)


class RueckwirkungTests(Basis):
    def daten(self, ab, zoll="2.2", land=""):
        return {"warennummer": "8481 8081", "ursprungsland": land, "drittlandszollsatz": D(zoll), "gueltig_ab": ab}

    def test_ersterfassung_darf_zurueckliegen(self):
        s = S.satz_anlegen(self.daten(date(2025, 1, 1)), self.admin)
        self.assertEqual(s.warennummer, "84818081")
        self.assertEqual(s.erfasst_von, self.admin)

    def test_keine_rueckwirkung_und_automatisches_beenden(self):
        alt = S.satz_anlegen(self.daten(date(2025, 1, 1)))
        with self.assertRaisesMessage(ZollFehler, "Keine Rückwirkung"):
            S.satz_anlegen(self.daten(GESTERN, "3"))
        morgen = HEUTE + timedelta(days=1)
        neu = S.satz_anlegen(self.daten(morgen, "3"))
        alt.refresh_from_db()
        self.assertEqual(alt.gueltig_bis, HEUTE)
        self.assertEqual(S.satz_finden("84818081", "CN"), alt)
        self.assertEqual(S.satz_finden("84818081", "CN", morgen), neu)
        with self.assertRaisesMessage(ZollFehler, "Überschneidung"):
            S.satz_anlegen(self.daten(morgen, "4"))

    def test_beenden_nicht_rueckwirkend(self):
        s = S.satz_anlegen(self.daten(date(2025, 1, 1)))
        with self.assertRaisesMessage(ZollFehler, "Keine Rückwirkung"):
            S.satz_beenden(s, HEUTE - timedelta(days=2))
        S.satz_beenden(s, GESTERN)
        s.refresh_from_db()
        self.assertEqual(s.gueltig_bis, GESTERN)
        with self.assertRaisesMessage(ZollFehler, "abgelaufen"):
            S.satz_beenden(s, HEUTE)

    def test_loeschen_nur_zukuenftig(self):
        s = S.satz_anlegen(self.daten(date(2025, 1, 1)))
        with self.assertRaises(ZollFehler):
            S.satz_loeschen(s)
        z = S.satz_anlegen(self.daten(HEUTE + timedelta(days=10), land="CN"))
        S.satz_loeschen(z)
        self.assertFalse(Zollsatz.objects.filter(pk=z.pk).exists())


class TriggerTests(Basis):
    def assertDbFehler(self, funktion):
        with self.assertRaises(DatabaseError), transaction.atomic():
            funktion()

    def test_wirksamer_satz_unveraenderbar(self):
        s = self.satz()
        qs = Zollsatz.objects.filter(pk=s.pk)
        self.assertDbFehler(lambda: qs.update(drittlandszollsatz=D(9)))
        self.assertDbFehler(lambda: qs.update(gueltig_bis=HEUTE - timedelta(days=5)))
        self.assertDbFehler(lambda: qs.delete())
        qs.update(gueltig_bis=GESTERN)  # Beenden ab gestern ist erlaubt
        self.assertDbFehler(lambda: qs.update(gueltig_bis=HEUTE))  # abgelaufen → gesperrt

    def test_zukuenftiger_satz_aenderbar(self):
        s = self.satz(ab=HEUTE + timedelta(days=30))
        Zollsatz.objects.filter(pk=s.pk).update(drittlandszollsatz=D(4))
        Zollsatz.objects.filter(pk=s.pk).delete()

    def test_kalkulation_unveraenderbar(self):
        self.satz()
        k = S.kalkulation_speichern([pos(10, 1000)], benutzer=self.admin)
        self.assertTrue(k.referenzwert)
        self.assertDbFehler(lambda: Einfuhrkalkulation.objects.filter(pk=k.pk).update(zoll=D(0)))
        self.assertDbFehler(lambda: k.positionen.update(zoll=D(0)))
        self.assertDbFehler(lambda: k.positionen.all().delete())


class RechenTests(Basis):
    def setUp(self):
        self.satz()

    def test_rechenbeispiel_fest(self):
        erg = S.berechnen([pos(100, 10000)], fracht_grenze=800, versicherung=200, fracht_inland=300,
                          nebenkosten=100)
        s = erg["summen"]
        self.assertEqual(s["zollwert"], D("11000.00"))
        self.assertEqual(s["zoll"], D("242.00"))
        self.assertEqual(s["eust_bemessung"], D("11542.00"))
        self.assertEqual(s["eust"], D("2192.98"))
        self.assertEqual(s["einstandswert"], D("11642.00"))
        self.assertEqual(erg["positionen"][0]["einstandspreis"], D("116.4200"))

    def test_fremdwaehrung(self):
        erg = S.berechnen([pos(100, 11000)], kurs=D("1.1"), fracht_grenze=800, versicherung=200)
        self.assertEqual(erg["summen"]["warenwert_eur"], D("10000.00"))
        self.assertEqual(erg["summen"]["zollwert"], D("11000.00"))
        self.assertEqual(erg["summen"]["zoll"], D("242.00"))

    def test_aufteilung_nach_gewicht_und_wert(self):
        p = [pos(10, 6000, bruttogewicht_kg=D(100)), pos(10, 4000, bruttogewicht_kg=D(300))]
        gew = S.berechnen(p, fracht_grenze=1000, aufteilung=A.GEWICHT)["positionen"]
        self.assertEqual([z["anteil_fracht_grenze"] for z in gew], [D("250.00"), D("750.00")])
        self.assertEqual([z["zoll"] for z in gew], [D("137.50"), D("104.50")])
        wert = S.berechnen(p, fracht_grenze=1000)["positionen"]
        self.assertEqual([z["anteil_fracht_grenze"] for z in wert], [D("600.00"), D("400.00")])
        with self.assertRaisesMessage(ZollFehler, "Bruttogewicht"):
            S.berechnen([pos(1, 10), pos(1, 10, bruttogewicht_kg=D(1))], fracht_grenze=10, aufteilung=A.GEWICHT)

    def test_rundungsrest(self):
        self.assertEqual(S.verteilen(D(100), [D(1), D(1), D(1)]), [D("33.34"), D("33.33"), D("33.33")])
        self.assertEqual(S.verteilen(D(10), [D(1), D(5), D(1)]), [D("1.43"), D("7.14"), D("1.43")])
        erg = S.berechnen([pos(1, 100), pos(1, 100), pos(1, 100)], fracht_inland=100)
        self.assertEqual(sum(z["anteil_fracht_inland"] for z in erg["positionen"]), D("100.00"))

    def test_praeferenz_und_manueller_satz(self):
        self.satz(land="KR", praeferenzzollsatz=D(0))
        ohne = S.berechnen([pos(1, 1000, land="KR")])["positionen"][0]
        mit = S.berechnen([pos(1, 1000, land="KR", praeferenzberechtigt=True)])["positionen"][0]
        self.assertEqual((ohne["zoll"], ohne["praeferenz"]), (D("22.00"), False))
        self.assertEqual((mit["zoll"], mit["praeferenz"]), (D("0.00"), True))
        manuell = S.berechnen([pos(1, 1000, nummer="", zollsatz_manuell=D("4.5"))])["positionen"][0]
        self.assertEqual((manuell["zoll"], manuell["eust_satz"]), (D("45.00"), D(19)))

    def test_fehler(self):
        with self.assertRaisesMessage(ZollFehler, "kein Zollsatz"):
            S.berechnen([pos(1, 10, nummer="85171200")])
        with self.assertRaisesMessage(ZollFehler, "keine Zolltarifnummer"):
            S.berechnen([pos(1, 10, nummer="")])
        with self.assertRaises(ZollFehler):
            S.berechnen([])
        with self.assertRaises(ZollFehler):
            S.berechnen([pos(1, 10)], kurs=0)

    def test_speichern_bestellung_und_einstandspreis(self):
        b = Bestellung.objects.exclude(typ="ANFRAGE").filter(positionen__isnull=False).distinct().first()
        Artikel.objects.filter(pk__in=b.positionen.values("artikel")).update(zolltarifnummer="84818081",
                                                                             ursprungsland="CN")
        k = S.kalkulation_speichern(S.eingaben_aus_bestellung(b), benutzer=self.einkauf, bestellung=b,
                                    fracht_grenze=100)
        self.assertEqual(k.lieferant, b.lieferant)
        self.assertEqual(k.positionen.count(), b.positionen.count())
        self.assertEqual(k.warenwert_eur, sum((p.betrag_netto for p in b.positionen.all()), D(0)).quantize(D("0.01")))
        self.assertTrue(k.nummer.startswith("EK-"))
        artikel = k.positionen.first().artikel
        self.assertEqual(S.referenz_einstandspreis(artikel).kalkulation, k)
        zeile = S.einstandspreise(artikel)[0]
        self.assertEqual(zeile["artikelnummer"], artikel.artikelnummer)
        self.assertIsNotNone(zeile["referenz_einstandspreis"])


class CsvTests(Basis):
    CSV = ("warennummer;ursprungsland;drittlandszollsatz;praeferenzzollsatz;eust_satz;gueltig_ab;gueltig_bis;"
           "quelle;bemerkung\n"
           "8481 8081;;2,2;;19;01.01.2026;;EZT;Präferenz egal\n"
           "84818081;KR;abc;;;01.01.2026;;;\n"
           "84818081;CN;2,2;;;32.01.2026;;;\n"
           ";CN;2,2;;;01.01.2026;;;\n"
           "84818081901;CN;2,2;;;01.01.2026;;;\n"
           "84818081;CHN;2,2;;;01.01.2026;;;\n"
           "\n"
           "8517;US;0;;7;2026-01-01;;;\n")

    def test_import_mit_fehlerzeilen(self):
        erg = S.csv_importieren(self.CSV.encode("cp1252"), self.admin)
        self.assertEqual((erg.gelesen, erg.importiert), (7, 2))
        self.assertEqual([nr for nr, _ in erg.fehler], [3, 4, 5, 6, 7])
        self.assertIn("keine Zahl", erg.fehler[0][1])
        self.assertIn("kein Datum", erg.fehler[1][1])
        s = Zollsatz.objects.get(warennummer="84818081")
        self.assertEqual((s.drittlandszollsatz, s.bemerkung), (D("2.2"), "Präferenz egal"))
        self.assertEqual(Zollsatz.objects.get(warennummer="8517").eust_satz, D(7))

    def test_nur_pruefen_und_komma(self):
        erg = S.csv_importieren(self.CSV, nur_pruefen=True)
        self.assertEqual((erg.importiert, len(erg.fehler)), (0, 5))
        self.assertFalse(Zollsatz.objects.exists())
        komma = "warennummer,drittlandszollsatz,gueltig_ab\n84818081,2.2,2026-01-01\n"
        self.assertEqual(S.csv_importieren(komma).importiert, 1)

    def test_kopf_und_doppelte(self):
        self.assertEqual(S.csv_importieren("a;b\n1;2\n").fehler[0][0], 1)
        self.assertEqual(S.csv_importieren("").fehler[0][1], "Die Datei ist leer.")
        S.csv_importieren(self.CSV)
        erg = S.csv_importieren(self.CSV)
        self.assertEqual(erg.importiert, 0)
        self.assertIn("Rückwirkung", erg.fehler[0][1])
        self.assertIn("warennummer", S.vorlage_csv())


class OberflaecheTests(Basis):
    def setUp(self):
        self.satz()
        self.client.force_login(self.einkauf)

    def test_seiten(self):
        k = S.kalkulation_speichern([pos(10, 1000, artikel=self.f5000)], benutzer=self.admin)
        b = Bestellung.objects.exclude(typ="ANFRAGE").first()
        s = Zollsatz.objects.get()
        for url in [reverse("zoll:saetze"), reverse("zoll:saetze") + "?pruefen_nummer=84818081&land=CN",
                    reverse("zoll:satz_neu"), reverse("zoll:satz_import"), reverse("zoll:vorlage"),
                    reverse("zoll:satz_detail", args=[s.pk]), reverse("zoll:kalkulationen"),
                    reverse("zoll:kalkulation_neu"), reverse("zoll:kalkulation_neu") + f"?artikel={self.f5000.pk}",
                    reverse("zoll:kalkulation_neu") + f"?bestellung={b.pk}",
                    reverse("zoll:kalkulation_detail", args=[k.pk]),
                    reverse("einkauf:detail", args=[b.pk]), reverse("stammdaten:index"),
                    reverse("reporting:bericht", args=["zoll.einstandspreise"])]:
            with self.subTest(url):
                self.assertEqual(self.client.get(url).status_code, 200)
        r = self.client.get(reverse("zoll:kalkulation_detail", args=[k.pk]))
        self.assertContains(r, "kein Zollbescheid")

    def test_satz_anlegen_und_beenden(self):
        r = self.client.post(reverse("zoll:satz_neu"), {
            "warennummer": "8517 1200", "ursprungsland": "cn", "drittlandszollsatz": "0", "eust_satz": "19",
            "gueltig_ab": "01.01.2026"})
        s = Zollsatz.objects.get(warennummer="85171200")
        self.assertRedirects(r, reverse("zoll:satz_detail", args=[s.pk]))
        self.assertEqual(s.ursprungsland, "CN")
        self.client.post(reverse("zoll:satz_detail", args=[s.pk]),
                         {"aktion": "beenden", "gueltig_bis": GESTERN.strftime("%d.%m.%Y")})
        s.refresh_from_db()
        self.assertEqual(s.gueltig_bis, GESTERN)

    def test_kalkulation_speichern(self):
        daten = {"stichtag": HEUTE.strftime("%d.%m.%Y"), "waehrung": "EUR", "kurs": "1", "aufteilung": "WERT",
                 "fracht_grenze": "800", "versicherung": "200", "fracht_inland": "300", "nebenkosten": "100",
                 "bezeichnung": "Test", "pos-TOTAL_FORMS": "1", "pos-INITIAL_FORMS": "0",
                 "pos-0-bezeichnung": "Ventil", "pos-0-menge": "100", "pos-0-warenwert": "10000",
                 "pos-0-warennummer": "84818081", "pos-0-ursprungsland": "CN"}
        r = self.client.post(reverse("zoll:kalkulation_neu"), {**daten, "aktion": "berechnen"})
        self.assertContains(r, "2.192,98")
        self.assertFalse(Einfuhrkalkulation.objects.exists())
        r = self.client.post(reverse("zoll:kalkulation_neu"), {**daten, "aktion": "speichern"})
        k = Einfuhrkalkulation.objects.get()
        self.assertRedirects(r, reverse("zoll:kalkulation_detail", args=[k.pk]))
        self.assertEqual((k.einstandswert, k.eust), (D("11642.00"), D("2192.98")))

    def test_csv_import_ueber_oberflaeche(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        datei = SimpleUploadedFile("saetze.csv", CsvTests.CSV.encode("utf-8"), content_type="text/csv")
        r = self.client.post(reverse("zoll:satz_import"), {"datei": datei})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Zeile")
        self.assertEqual(Zollsatz.objects.filter(warennummer="8517").count(), 1)

    def test_rechte(self):
        self.client.force_login(self.gast)
        self.assertEqual(self.client.get(reverse("zoll:saetze")).status_code, 200)
        self.assertEqual(self.client.get(reverse("zoll:kalkulationen")).status_code, 200)
        for url in (reverse("zoll:satz_neu"), reverse("zoll:satz_import")):
            with self.subTest(url):
                self.assertEqual(self.client.get(url).status_code, 403)
        s = Zollsatz.objects.get()
        r = self.client.post(reverse("zoll:satz_detail", args=[s.pk]), {"aktion": "beenden",
                                                                         "gueltig_bis": GESTERN.strftime("%d.%m.%Y")})
        self.assertEqual(r.status_code, 403)

    def test_query_budget(self):
        for i in range(12):
            self.satz(nummer=f"8481{i:04d}", land="CN")
            S.kalkulation_speichern([pos(1, 100), pos(2, 200)], benutzer=self.admin)
        api = APIClient()
        api.force_authenticate(self.einkauf)
        for client, url in [(self.client, reverse("zoll:saetze")), (self.client, reverse("zoll:kalkulationen")),
                            (api, "/api/v1/zoll/saetze/"), (api, "/api/v1/zoll/kalkulationen/")]:
            with self.subTest(url), CaptureQueriesContext(connection) as ctx:
                self.assertEqual(client.get(url).status_code, 200)
            self.assertLessEqual(len(ctx), 15, url)


class ApiTests(Basis):
    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(self.einkauf)

    def test_satz_anlegen_finden_beenden(self):
        r = self.api.post("/api/v1/zoll/saetze/", {"warennummer": "8481 8081", "drittlandszollsatz": "2.2",
                                                   "gueltig_ab": "2026-01-01"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        sid = r.json()["id"]
        r = self.api.get("/api/v1/zoll/saetze/finden/", {"warennummer": "8481808190", "ursprungsland": "CN"})
        self.assertEqual((r.status_code, r.json()["id"]), (200, sid))
        self.assertEqual(self.api.get("/api/v1/zoll/saetze/finden/", {"warennummer": "85"}).status_code, 404)
        self.assertEqual(self.api.get("/api/v1/zoll/saetze/finden/").status_code, 400)
        r = self.api.post("/api/v1/zoll/saetze/", {"warennummer": "84818081", "drittlandszollsatz": "3",
                                                   "gueltig_ab": str(GESTERN)}, format="json")
        self.assertEqual(r.status_code, 409)
        r = self.api.post(f"/api/v1/zoll/saetze/{sid}/beenden/", {"gueltig_bis": str(GESTERN)}, format="json")
        self.assertEqual((r.status_code, r.json()["status"]), (200, "abgelaufen"))
        self.assertEqual(self.api.get("/api/v1/zoll/saetze/", {"gueltig_am": str(HEUTE)}).json()["count"], 0)

    def test_kalkulation_berechnen_und_speichern(self):
        Zollsatz.objects.create(warennummer="84818081", drittlandszollsatz=D("2.2"), gueltig_ab=date(2026, 1, 1))
        Artikel.objects.filter(pk=self.f5000.pk).update(zolltarifnummer="84818081", ursprungsland="CN")
        daten = {"fracht_grenze": "800", "versicherung": "200", "fracht_inland": "300", "nebenkosten": "100",
                 "positionen": [{"artikel": self.f5000.pk, "menge": "100", "warenwert": "10000"}]}
        r = self.api.post("/api/v1/zoll/kalkulationen/berechnen/", daten, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["summen"]["eust"], "2192.98")
        self.assertTrue(r.json()["referenzwert"])
        self.assertFalse(Einfuhrkalkulation.objects.exists())
        r = self.api.post("/api/v1/zoll/kalkulationen/", daten, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["einstandswert"], "11642.00")
        self.assertEqual(r.json()["positionen"][0]["warennummer"], "84818081")
        kid = r.json()["id"]
        self.assertEqual(self.api.get(f"/api/v1/zoll/kalkulationen/{kid}/").status_code, 200)
        self.assertEqual(self.api.get("/api/v1/zoll/kalkulationen/", {"artikel": self.f5000.pk}).json()["count"], 1)
        self.assertEqual(self.api.delete(f"/api/v1/zoll/kalkulationen/{kid}/").status_code, 405)
        r = self.api.post("/api/v1/zoll/kalkulationen/berechnen/",
                          {"positionen": [{"menge": "1", "warenwert": "1", "warennummer": "99999999"}]}, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.api.post("/api/v1/zoll/kalkulationen/berechnen/", {}, format="json").status_code, 400)

    def test_rechte(self):
        gast = APIClient()
        gast.force_authenticate(self.gast)
        self.assertEqual(gast.get("/api/v1/zoll/saetze/").status_code, 200)
        r = gast.post("/api/v1/zoll/saetze/", {"warennummer": "84818081", "drittlandszollsatz": "2",
                                               "gueltig_ab": "2026-01-01"}, format="json")
        self.assertEqual(r.status_code, 403)
        r = gast.post("/api/v1/zoll/kalkulationen/berechnen/",
                      {"positionen": [{"menge": "1", "warenwert": "1", "zollsatz_manuell": "1"}]}, format="json")
        self.assertEqual(r.status_code, 403)
