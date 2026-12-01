"""Tests Forecasting & Bestellvorschläge (Feature 12): Prognoseverfahren, Verbrauchshistorie, Dispositionsrechnung,
Prognoselauf, Übernahme/Ändern/Verwerfen mit Protokoll, Rechte, Oberfläche, REST-API, Query-Budget, Job, Befehl,
Widget."""
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.jobs.models import Job
from apps.jobs.queue import sofort_ausfuehren
from apps.lager import services as lager
from apps.lager.models import ArtikelLager, Bestandsart, Lagerbewegung, Lagerort
from apps.stammdaten.models import Artikel, Geschaeftspartner

from . import disposition, prognose
from .models import (Bestellung, Bestellvorschlag, BestellvorschlagProtokoll, EinkaufFehler, Prognose,
                     Prognoseeinstellung, Prognoselauf)

User = get_user_model()
V = Bestellvorschlag.Status
M = Prognoseeinstellung.Methode
D = Decimal


# ---------------------------------------------------------------- Verfahren (reine Funktionen)

class VerfahrenTests(SimpleTestCase):
    def test_gleitender_durchschnitt(self):
        ex, naechster = prognose.gleitender_durchschnitt([10, 20, 30, 40], 3)
        self.assertEqual(ex, [None, None, None, 20])
        self.assertEqual(naechster, 30)
        self.assertEqual(prognose.gleitender_durchschnitt([], 3), ([], 0.0))

    def test_exponentielle_glaettung(self):
        ex, s = prognose.exponentielle_glaettung([10, 20, 20], 0.5)
        self.assertEqual(ex, [None, 10, 15])
        self.assertEqual(s, 17.5)
        self.assertEqual(prognose.exponentielle_glaettung([], 0.3), ([], 0.0))

    def test_mape_ignoriert_monate_ohne_verbrauch(self):
        self.assertEqual(prognose.mape([10, 20, 0, 40], [None, 10, 5, 30]), 37.5)  # (50 % + 25 %) / 2
        self.assertIsNone(prognose.mape([0, 0], [None, 1]))
        # nur die letzten 12 Monate zählen
        self.assertEqual(prognose.mape([100] + [10] * 12, [1] + [10] * 12), 0)

    def test_saisonfaktoren(self):
        achse = prognose.monate(date(2027, 1, 15), 24)
        self.assertIsNone(prognose.saisonfaktoren([5] * 23, achse[:23]))
        self.assertIsNone(prognose.saisonfaktoren([0] * 24, achse))
        reihe = [30 if m.month == 12 else 10 for m in achse]
        f = prognose.saisonfaktoren(reihe, achse)
        mittel = (30 * 2 + 10 * 22) / 24
        self.assertAlmostEqual(f[12], 30 / mittel)
        self.assertAlmostEqual(f[6], 10 / mittel)

    def test_monate_ohne_laufenden_monat(self):
        achse = prognose.monate(date(2027, 3, 20), 3)
        self.assertEqual(achse, [date(2026, 12, 1), date(2027, 1, 1), date(2027, 2, 1)])

    def test_automatik_waehlt_kleinsten_mape(self):
        achse = prognose.monate(date(2027, 1, 1), 24)
        konstant = prognose.berechnen([12.0] * 24, achse)
        self.assertEqual(konstant["methode"], M.GD)  # Gleichstand → einfacheres Verfahren
        self.assertEqual(konstant["mape"], 0)
        self.assertAlmostEqual(konstant["tagesbedarf"], 12 / (365 / 12))
        self.assertEqual(len(konstant["werte"]), 6)
        self.assertEqual(konstant["werte"][0]["monat"], "2027-01")
        # ausgeprägte Saison (Dezember dreifach) → Saisonverfahren gewinnt und prognostiziert den Dezember höher
        reihe = [30.0 if m.month == 12 else 10.0 for m in achse]
        erg = prognose.berechnen(reihe, achse, horizont=12)
        self.assertEqual(erg["methode"], M.SAISON)
        self.assertLess(erg["vergleich"][M.SAISON], erg["vergleich"][M.GD])
        dez = next(w["menge"] for w in erg["werte"] if w["monat"].endswith("-12"))
        jun = next(w["menge"] for w in erg["werte"] if w["monat"].endswith("-06"))
        self.assertGreater(dez, 2 * jun)

    def test_feste_methode_und_saison_ohne_historie(self):
        achse = prognose.monate(date(2027, 1, 1), 12)
        reihe = [float(i) for i in range(1, 13)]
        gd = prognose.berechnen(reihe, achse, M.GD, perioden=2)
        self.assertEqual((gd["methode"], gd["monatsbedarf"]), (M.GD, 11.5))
        es = prognose.berechnen(reihe, achse, M.SAISON, alpha=0.5)
        self.assertEqual(es["methode"], M.ES)
        self.assertIn("mindestens 24 Monate", es["hinweis"])
        self.assertNotIn(M.SAISON, es["vergleich"])

    def test_leere_historie(self):
        erg = prognose.berechnen([0.0] * 24, prognose.monate(date(2027, 1, 1), 24))
        self.assertEqual((erg["methode"], erg["mape"], erg["tagesbedarf"]), (M.GD, None, 0.0))


# ---------------------------------------------------------------- Dispositionsrechnung (reine Funktion)

def lagerdaten(**werte):
    basis = {"mindestbestand": D(0), "meldebestand": D(0), "bestellmenge": D(0), "wiederbeschaffungszeit_tage": 0}
    return SimpleNamespace(**{**basis, **{k: D(v) if k != "wiederbeschaffungszeit_tage" else v
                                          for k, v in werte.items()}})


class RechnungTests(SimpleTestCase):
    HEUTE = date(2027, 3, 1)

    def rechnen(self, ld, **werte):
        basis = {"frei": D(100), "reserviert": D(30), "fa": D(10), "stl": D(0), "bestellt": D(20),
                 "tagesbedarf": 0, "eintrag": None, "heute": self.HEUTE, "reichweite": 30}
        return disposition.rechnen(ld, **{**basis, **werte})

    def test_kein_vorschlag_ueber_ausloeseschwelle(self):
        ld = lagerdaten(mindestbestand=50, wiederbeschaffungszeit_tage=10)
        self.assertIsNone(self.rechnen(ld, tagesbedarf=2))  # verfügbar 80 ≥ 50 + 2 × 10

    def test_vorschlag_mit_losgroesse_und_begruendung(self):
        ld = lagerdaten(mindestbestand=50, bestellmenge=200, wiederbeschaffungszeit_tage=10)
        erg = self.rechnen(ld, tagesbedarf=4)
        w = erg["werte"]
        self.assertEqual(w["verfuegbar"], D(80))
        self.assertEqual(w["ausloeseschwelle"], D(90))
        self.assertEqual(w["zielbestand"], D(210))       # 50 + 4 × (10 + 30)
        self.assertEqual(erg["netto"], D(130))
        self.assertEqual(erg["menge"], D(200))           # Losgröße
        self.assertFalse(erg["kritisch"])
        self.assertEqual(erg["bedarfstermin"], self.HEUTE + timedelta(days=7))  # (80 − 50) / 4
        self.assertEqual(erg["liefertermin"], self.HEUTE + timedelta(days=10))
        text = disposition.begruendung(w, "m")
        for teil in ("Verfügbar 80 m", "− reserviert (Aufträge) 30", "− FA-Material 10", "+ bestellt 20",
                     "Auslöseschwelle 90 m", "Zielbestand 210 m", "Nettobedarf 130 m", "Losgröße 200"):
            self.assertIn(teil, text)
        self.assertNotIn("Kritisch", text)

    def test_meldebestand_und_kritisch(self):
        ld = lagerdaten(mindestbestand=50, meldebestand=120)
        erg = self.rechnen(ld, frei=D(10), stl=D(5))
        self.assertEqual(erg["werte"]["verfuegbar"], D(-15))
        self.assertEqual(erg["menge"], D(135))           # bis Meldebestand 120
        self.assertTrue(erg["kritisch"])
        self.assertEqual(erg["bedarfstermin"], self.HEUTE)
        self.assertIn("Kritisch", disposition.begruendung(erg["werte"]))
        self.assertIn("Stücklistenbedarf 5", disposition.begruendung(erg["werte"]))

    def test_mindestmenge_und_verpackungseinheit_aus_katalog(self):
        eintrag = SimpleNamespace(lieferzeit_tage=14, mindestmenge=D(40), verpackungseinheit=D(25),
                                  in_lagereinheit=lambda x: x, umrechnungsfaktor=D(1))
        ld = lagerdaten(mindestbestand=10)
        from unittest import mock
        with mock.patch("apps.einkauf.katalog.menge_runden", side_effect=lambda e, m: ((m + 24) // 25) * 25):
            erg = self.rechnen(ld, frei=D(0), reserviert=D(0), fa=D(0), bestellt=D(0), eintrag=eintrag)
        self.assertEqual(erg["werte"]["wbz_tage"], 14)   # Lieferzeit aus dem Katalog, da keine WBZ gepflegt
        self.assertEqual(erg["menge"], D(50))            # Mindestmenge 40 → auf VE 25 gerundet


# ---------------------------------------------------------------- Daten-Hilfen

class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        cls.einkauf = User.objects.get(username="einkauf")
        cls.lager = User.objects.get(username="lager")        # Einkauf nur lesen
        cls.vertrieb = User.objects.get(username="vertrieb")  # kein Einkauf
        cls.schmidt = Geschaeftspartner.objects.get(name="Stahlhandel Schmidt GmbH")
        cls.becker = Geschaeftspartner.objects.get(name="Normteile Becker KG")
        cls.kunde = Geschaeftspartner.objects.filter(ist_kunde=True).order_by("pk").first()
        cls.vorlage = Artikel.objects.get(artikelnummer="R-1010")
        cls.rl = Lagerort.objects.get(code="RL")

    @classmethod
    def artikel(cls, nummer, lieferant=None, preis="2.50", **lagerwerte):
        a = Artikel.objects.create(artikelnummer=nummer, bezeichnung=f"Testartikel {nummer}", einheit=cls.vorlage.einheit,
                                   steuersatz=cls.vorlage.steuersatz, einkaufspreis=D(preis))
        ArtikelLager.objects.update_or_create(artikel=a, defaults={
            "bevorzugter_lieferant": lieferant, "standard_lagerort": cls.rl,
            **{k: D(v) if k != "wiederbeschaffungszeit_tage" else v for k, v in lagerwerte.items()}})
        return a

    def reservieren(self, artikel, menge):
        from apps.vertrieb.models import Auftrag, AuftragPosition

        auftrag = Auftrag.objects.create(partner=self.kunde)
        AuftragPosition.objects.create(auftrag=auftrag, artikel=artikel, menge=D(menge), einzelpreis=D(1),
                                       steuersatz=D(19))
        return auftrag

    def lauf(self, ids=None, **kw):
        return disposition.lauf(benutzer=self.einkauf, artikel_ids=ids, **kw)

    def vorschlag(self, artikel):
        return Bestellvorschlag.objects.filter(artikel=artikel).exclude(status=V.VERWORFEN).get()


class VerbrauchTests(Basis):
    def test_verbrauch_aus_lagerbewegungen(self):
        a = self.artikel("T-VB")
        heute = timezone.localdate()
        achse = prognose.monate(heute, 24)
        frei = (self.rl, None, Bestandsart.FREI)
        lager.buchen(Lagerbewegung.Art.ZUGANG, a, 5000, nach=frei, preis=D(1), buchungsdatum=achse[0])
        for m in achse[-12:]:
            lager.buchen(Lagerbewegung.Art.ABGANG, a, 30, von=frei, quelle="lieferschein", buchungsdatum=m)
        lager.buchen(Lagerbewegung.Art.ABGANG, a, 20, von=frei, quelle="produktion", buchungsdatum=achse[-1])
        lager.buchen(Lagerbewegung.Art.ZUGANG, a, 5, nach=frei, preis=D(1), quelle="lieferschein_storno",
                     buchungsdatum=achse[-1] + timedelta(days=3))
        # zählt nicht als Verbrauch: manuelle Abgänge (z. B. Inventur/Ausbuchung) und der laufende Monat
        lager.buchen(Lagerbewegung.Art.ABGANG, a, 999, von=frei, quelle="manuell", buchungsdatum=achse[-2])
        lager.buchen(Lagerbewegung.Art.ABGANG, a, 999, von=frei, quelle="lieferschein", buchungsdatum=heute)
        with CaptureQueriesContext(connection) as q:
            reihe = prognose.verbrauch([a.pk], achse)[a.pk]
        self.assertLessEqual(len(q), 2)
        self.assertEqual(reihe[:12], [0.0] * 12)
        self.assertEqual(reihe[12:23], [30.0] * 11)
        self.assertEqual(reihe[23], 45.0)                # 30 + 20 − 5 Storno
        erg = prognose.fuer_artikel([a.pk], heute)[a.pk]
        self.assertEqual(len(erg["historie"]), 24)
        self.assertGreater(erg["tagesbedarf"], 0.9)


# ---------------------------------------------------------------- Prognoselauf und Disposition

class LaufTests(Basis):
    def test_lauf_mit_demodaten(self):
        lauf = self.lauf(quelle=Prognoselauf.Quelle.BEFEHL)
        self.assertEqual(lauf.quelle, "BEFEHL")
        self.assertEqual(lauf.artikel_anzahl, ArtikelLager.objects.filter(artikel__aktiv=True).count())
        self.assertEqual(Prognose.objects.count(), lauf.artikel_anzahl)
        self.assertIsNotNone(lauf.beendet_am)
        eigen = disposition.eigenfertigung_ids()
        self.assertTrue(eigen)
        self.assertFalse(Bestellvorschlag.objects.filter(artikel_id__in=eigen).exists())
        v = Bestellvorschlag.objects.get(artikel=self.vorlage)
        self.assertEqual((v.status, v.lieferant, v.lauf), (V.OFFEN, self.schmidt, lauf))
        d = {k: D(x) for k, x in v.details.items() if k in ("frei", "reserviert", "fa_bedarf", "stueckliste",
                                                              "bestellt", "verfuegbar")}
        self.assertEqual(d["verfuegbar"], d["frei"] - d["reserviert"] - d["fa_bedarf"] - d["stueckliste"]
                         + d["bestellt"])
        self.assertGreater(d["stueckliste"], 0)          # Stücklistenauflösung offener Aufträge
        self.assertEqual(d["stueckliste"], disposition.stuecklistenbedarf(disposition.freie_bestaende(), eigen)
                         [self.vorlage.pk])
        self.assertIn("Auslöseschwelle", v.begruendung)
        self.assertEqual(lauf.vorschlaege_anzahl, Bestellvorschlag.objects.count())

    def test_reservierung_und_kritisch(self):
        a = self.artikel("T-RES", self.schmidt, mindestbestand=10, wiederbeschaffungszeit_tage=5)
        self.reservieren(a, 25)
        self.lauf([a.pk])
        v = self.vorschlag(a)
        self.assertEqual(D(v.details["reserviert"]), D(25))
        self.assertEqual(v.menge, D(35))                 # −25 → Sicherheitsbestand 10
        self.assertTrue(v.kritisch)
        self.assertEqual(v.einzelpreis, D("2.5"))        # kein Katalogeintrag → Artikel-Einkaufspreis
        self.assertEqual(v.liefertermin, timezone.localdate() + timedelta(days=5))
        self.assertEqual(v.betrag, D("87.50"))

    def test_fa_materialbedarf_fliesst_ein(self):
        bedarf = disposition.fa_materialbedarf()
        self.assertTrue(bedarf)                          # Demodaten enthalten Fertigungsaufträge
        self.lauf()
        for v in Bestellvorschlag.objects.all():
            self.assertEqual(D(v.details["fa_bedarf"]), bedarf.get(v.artikel_id, D(0)))

    def test_ohne_bedarf_kein_vorschlag_und_abgeschaltet(self):
        a = self.artikel("T-NULL")
        b = self.artikel("T-AUS", mindestbestand=10)
        Prognoseeinstellung.objects.create(artikel=b, aktiv=False)
        lauf = self.lauf([a.pk, b.pk])
        self.assertEqual(lauf.artikel_anzahl, 1)
        self.assertFalse(Bestellvorschlag.objects.filter(artikel__in=[a, b]).exists())

    def test_neuer_lauf_ersetzt_offene_und_schont_bearbeitete(self):
        a = self.artikel("T-A", self.schmidt, mindestbestand=10)
        b = self.artikel("T-B", self.schmidt, mindestbestand=10)
        c = self.artikel("T-C", self.schmidt, mindestbestand=10)
        self.lauf([a.pk, b.pk, c.pk])
        va, vb, vc = self.vorschlag(a), self.vorschlag(b), self.vorschlag(c)
        disposition.aendern(vb, self.einkauf, menge=D(99))
        disposition.verwerfen([vc], self.einkauf, "Artikel läuft aus")
        self.lauf([a.pk, b.pk, c.pk])
        self.assertFalse(Bestellvorschlag.objects.filter(pk=va.pk).exists())
        self.assertEqual(self.vorschlag(a).status, V.OFFEN)
        self.assertEqual(Bestellvorschlag.objects.get(artikel=b).menge, D(99))
        self.assertEqual(list(Bestellvorschlag.objects.filter(artikel=c).values_list("status", flat=True)),
                         [V.VERWORFEN])
        with override_settings(ERP_FORECAST_VERWERFEN_TAGE=-1):
            self.lauf([c.pk])
        self.assertEqual(Bestellvorschlag.objects.filter(artikel=c, status=V.OFFEN).count(), 1)


# ---------------------------------------------------------------- Aktionen: übernehmen, ändern, verwerfen

class AktionenTests(Basis):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.a = cls.artikel("T-S1", cls.schmidt, mindestbestand=10)
        cls.b = cls.artikel("T-S2", cls.schmidt, mindestbestand=20)
        cls.c = cls.artikel("T-B1", cls.becker, mindestbestand=5)
        cls.ohne = cls.artikel("T-OHNE", mindestbestand=5)

    def setUp(self):
        self.lauf([self.a.pk, self.b.pk, self.c.pk, self.ohne.pk])
        self.v = {x.artikel.artikelnummer: x for x in Bestellvorschlag.objects.select_related("artikel")}

    def test_uebernahme_je_lieferant_ohne_nummer(self):
        self.assertIsNone(self.v["T-OHNE"].lieferant)
        self.assertIn("bitte Lieferant wählen", self.v["T-OHNE"].begruendung)
        vorher = Bestellung.objects.count()
        bestellungen, ohne = disposition.uebernehmen(list(self.v.values()), self.einkauf)
        self.assertEqual(Bestellung.objects.count(), vorher + 2)
        self.assertEqual([v.artikel.artikelnummer for v in ohne], ["T-OHNE"])
        je = {b.lieferant: b for b in bestellungen}
        self.assertEqual(set(je), {self.schmidt, self.becker})
        bs = je[self.schmidt]
        self.assertEqual((bs.status, bs.nummer, bs.typ), (Bestellung.Status.ENTWURF, "", Bestellung.Typ.BESTELLUNG))
        self.assertEqual(sorted(p.artikel.artikelnummer for p in bs.positionen.all()), ["T-S1", "T-S2"])
        self.assertEqual(bs.erstellt_von, self.einkauf)
        self.assertIn("Bestellvorschlag aus Disposition/Prognose", bs.kopftext)
        pos = bs.positionen.get(artikel=self.b)
        self.assertEqual((pos.menge, pos.einzelpreis), (D(20), D("2.5")))
        self.assertEqual(bs.summe_netto, D("75.00"))
        v = Bestellvorschlag.objects.get(pk=self.v["T-S2"].pk)
        self.assertEqual((v.status, v.bestellposition, v.bearbeitet_von), (V.UEBERNOMMEN, pos, self.einkauf))
        p = v.protokoll.get()
        self.assertEqual((p.aktion, p.nachher["bestellung"], p.benutzer), ("UEBERNOMMEN", bs.pk, self.einkauf))
        # kein zweites Mal, und der nächste Lauf rechnet den Entwurf als offene Bestellung
        with self.assertRaises(EinkaufFehler):
            disposition.uebernehmen([v], self.einkauf)
        self.lauf([self.a.pk, self.b.pk])
        self.assertFalse(Bestellvorschlag.objects.filter(artikel__in=[self.a, self.b], status=V.OFFEN).exists())
        # Freigabe vergibt die Nummer wie bei jeder Bestellung
        from . import services
        self.assertRegex(services.freigeben(bs, self.einkauf).nummer, r"^EK-")

    def test_uebernahme_nur_ohne_lieferant(self):
        with self.assertRaisesMessage(EinkaufFehler, "hat einen Lieferanten"):
            disposition.uebernehmen([self.v["T-OHNE"]], self.einkauf)
        self.assertEqual(Bestellvorschlag.objects.get(pk=self.v["T-OHNE"].pk).status, V.OFFEN)

    def test_aendern_mit_protokoll(self):
        v = disposition.aendern(self.v["T-OHNE"], self.einkauf, menge=D(12), lieferant=self.becker,
                                einzelpreis=D("3.10"), text="Rahmenvertrag")
        self.assertEqual((v.status, v.menge, v.lieferant, v.einzelpreis), (V.GEAENDERT, D(12), self.becker,
                                                                           D("3.10")))
        self.assertEqual(v.menge_berechnet, D(5))
        p = v.protokoll.get()
        self.assertEqual((p.vorher["menge"], p.nachher["menge"], p.text), ("5.000", "12.000", "Rahmenvertrag"))
        self.assertIsNone(p.vorher["lieferant"])
        # ohne Änderung kein Protokolleintrag
        disposition.aendern(v, self.einkauf, menge=D(12))
        self.assertEqual(v.protokoll.count(), 1)
        with self.assertRaises(EinkaufFehler):
            disposition.aendern(v, self.einkauf, menge=D(0))
        with self.assertRaisesMessage(EinkaufFehler, "nicht als Lieferant"):
            disposition.aendern(v, self.einkauf, lieferant=self.kunde)
        bestellungen, _ = disposition.uebernehmen([v], self.einkauf)
        self.assertEqual(bestellungen[0].lieferant, self.becker)
        self.assertEqual(bestellungen[0].positionen.get().einzelpreis, D("3.10"))

    def test_verwerfen_mit_grund(self):
        with self.assertRaisesMessage(EinkaufFehler, "Grund"):
            disposition.verwerfen([self.v["T-S1"]], self.einkauf, "  ")
        self.assertEqual(disposition.verwerfen([self.v["T-S1"], self.v["T-B1"]], self.einkauf, "Lager voll"), 2)
        v = Bestellvorschlag.objects.get(pk=self.v["T-S1"].pk)
        self.assertEqual((v.status, v.verwerfgrund), (V.VERWORFEN, "Lager voll"))
        with self.assertRaises(EinkaufFehler):
            disposition.aendern(v, self.einkauf, menge=D(3))

    def test_protokoll_unveraenderlich(self):
        disposition.verwerfen([self.v["T-S1"]], self.einkauf, "Test")
        p = BestellvorschlagProtokoll.objects.get()
        p.text = "manipuliert"
        with self.assertRaises(EinkaufFehler):
            p.save()
        with self.assertRaises(EinkaufFehler):
            p.delete()

    def test_rechte(self):
        for aktion in (lambda: disposition.uebernehmen([self.v["T-S1"]], self.lager),
                       lambda: disposition.aendern(self.v["T-S1"], self.lager, menge=D(3)),
                       lambda: disposition.verwerfen([self.v["T-S1"]], self.lager, "x"),
                       lambda: disposition.uebernehmen([self.v["T-S1"]], self.vertrieb)):
            with self.assertRaises(PermissionDenied):
                aktion()
        self.assertEqual(Bestellvorschlag.objects.get(pk=self.v["T-S1"].pk).status, V.OFFEN)
        self.assertFalse(BestellvorschlagProtokoll.objects.exists())


# ---------------------------------------------------------------- Oberfläche

class OberflaecheTests(Basis):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.a = cls.artikel("T-UI", cls.schmidt, mindestbestand=10)

    def setUp(self):
        cache.clear()
        self.lauf()
        self.v = self.vorschlag(self.a)

    def test_seiten_einkauf(self):
        self.client.force_login(self.einkauf)
        for url in (reverse("einkauf:disposition"), reverse("einkauf:disposition") + "?status=alle&kritisch=1",
                    reverse("einkauf:disposition") + f"?lieferant={self.schmidt.pk}&q=T-UI",
                    reverse("einkauf:disposition") + "?lieferant=ohne",
                    reverse("einkauf:disposition_vorschlag", args=[self.v.pk]),
                    reverse("einkauf:prognose_liste"), reverse("einkauf:prognose_liste") + "?sortierung=mape&methode=GD",
                    reverse("einkauf:prognose_artikel", args=[self.a.pk]), reverse("einkauf:index"),
                    reverse("core:hilfe_artikel", args=["forecasting"])):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
        r = self.client.get(reverse("einkauf:disposition") + "?q=T-UI")
        self.assertContains(r, "T-UI")
        self.assertContains(r, "Übernehmen")
        self.assertContains(r, reverse("core:hilfe_artikel", args=["forecasting"]))

    def test_uebernehmen_und_verwerfen_ueber_oberflaeche(self):
        self.client.force_login(self.einkauf)
        url = reverse("einkauf:disposition")
        r = self.client.post(url, {"vorschlag": [self.v.pk], "uebernehmen": "1"})
        b = Bestellung.objects.get(positionen__artikel=self.a)
        self.assertRedirects(r, reverse("einkauf:detail", args=[b.pk]), fetch_redirect_response=False)
        self.assertEqual(b.status, Bestellung.Status.ENTWURF)
        andere = Bestellvorschlag.objects.filter(status=V.OFFEN).first()
        self.client.post(url, {"vorschlag": [andere.pk], "verwerfen": "1", "grund": ""})
        self.assertEqual(Bestellvorschlag.objects.get(pk=andere.pk).status, V.OFFEN)  # Grund fehlt
        self.client.post(url, {"vorschlag": [andere.pk], "verwerfen": "1", "grund": "doppelt"})
        self.assertEqual(Bestellvorschlag.objects.get(pk=andere.pk).status, V.VERWORFEN)

    def test_aendern_und_prognoseeinstellung(self):
        self.client.force_login(self.einkauf)
        r = self.client.post(reverse("einkauf:disposition_vorschlag", args=[self.v.pk]),
                             {"menge": "40", "lieferant": self.becker.pk, "einzelpreis": "", "text": "mehr"})
        self.assertEqual(r.status_code, 302)
        self.v.refresh_from_db()
        self.assertEqual((self.v.status, self.v.menge, self.v.lieferant), (V.GEAENDERT, D(40), self.becker))
        r = self.client.post(reverse("einkauf:prognose_artikel", args=[self.a.pk]),
                             {"methode": "ES", "perioden": "4", "alpha": "0.5", "aktiv": "on"})
        self.assertEqual(r.status_code, 302)
        e = Prognoseeinstellung.objects.get(artikel=self.a)
        self.assertEqual((e.methode, e.perioden, e.alpha, e.geaendert_von), ("ES", 4, D("0.50"), self.einkauf))

    def test_rechte_oberflaeche(self):
        self.client.force_login(self.vertrieb)
        for url in (reverse("einkauf:disposition"), reverse("einkauf:prognose_liste"),
                    reverse("einkauf:disposition_vorschlag", args=[self.v.pk])):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.client.force_login(self.lager)
        r = self.client.get(reverse("einkauf:disposition"))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'name="uebernehmen"')
        self.client.post(reverse("einkauf:disposition"), {"vorschlag": [self.v.pk], "uebernehmen": "1"})
        self.assertEqual(Bestellvorschlag.objects.get(pk=self.v.pk).status, V.OFFEN)
        self.assertEqual(self.client.post(reverse("einkauf:prognoselauf")).status_code, 403)
        self.assertEqual(self.client.post(reverse("einkauf:disposition_vorschlag", args=[self.v.pk]),
                                          {"menge": "1"}).status_code, 403)
        self.assertEqual(self.client.post(reverse("einkauf:prognose_artikel", args=[self.a.pk]),
                                          {"methode": "GD"}).status_code, 403)

    def test_lauf_direkt_und_als_job(self):
        self.client.force_login(self.einkauf)
        r = self.client.post(reverse("einkauf:prognoselauf"))
        self.assertRedirects(r, reverse("einkauf:disposition"), fetch_redirect_response=False)
        self.assertEqual(Prognoselauf.objects.first().gestartet_von, self.einkauf)
        with override_settings(ERP_FORECAST_JOB_AB=1):
            r = self.client.post(reverse("einkauf:prognoselauf"))
        job = Job.objects.get(typ="einkauf.prognoselauf")
        self.assertRedirects(r, reverse("jobs:detail", args=[job.pk]), fetch_redirect_response=False)
        anzahl = Prognoselauf.objects.count()
        sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.ERLEDIGT, job.fehler if hasattr(job, "fehler") else "")
        self.assertEqual(Prognoselauf.objects.count(), anzahl + 1)
        self.assertEqual(Prognoselauf.objects.first().quelle, "JOB")

    def test_widget(self):
        self.client.force_login(self.einkauf)
        r = self.client.get(reverse("core:dashboard_widget", args=["bestellvorschlaege"]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "T-UI")
        self.client.force_login(self.vertrieb)
        r = self.client.get(reverse("core:dashboard_widget", args=["bestellvorschlaege"]))
        self.assertNotContains(r, "T-UI", status_code=r.status_code)


# ---------------------------------------------------------------- REST-API

class ApiTests(Basis):
    URL = "/api/v1/einkauf/bestellvorschlaege/"

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.a = cls.artikel("T-API1", cls.schmidt, mindestbestand=10)
        cls.b = cls.artikel("T-API2", None, meldebestand=10)
        cls.reservieren(cls, cls.a, 50)

    def setUp(self):
        self.lauf([self.a.pk, self.b.pk])
        self.va, self.vb = self.vorschlag(self.a), self.vorschlag(self.b)
        self.c = APIClient()
        self.c.force_authenticate(self.einkauf)

    def test_liste_und_filter(self):
        r = self.c.get(self.URL)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["count"], 2)
        z = next(x for x in r.data["results"] if x["artikelnummer"] == "T-API1")
        self.assertEqual((z["lieferant_name"], z["status"], z["kritisch"]), (self.schmidt.name, "OFFEN", True))
        self.assertIn("Auslöseschwelle", z["begruendung"])
        self.assertEqual(z["details"]["reserviert"], "50.000")
        self.assertEqual(self.c.get(self.URL, {"kritisch": "true"}).data["count"], 1)
        self.assertEqual(self.c.get(self.URL, {"ohne_lieferant": "true"}).data["results"][0]["artikelnummer"],
                         "T-API2")
        self.assertEqual(self.c.get(self.URL, {"lieferant": self.schmidt.pk}).data["count"], 1)
        self.assertEqual(self.c.get(self.URL, {"status": "UEBERNOMMEN"}).data["count"], 0)
        self.assertEqual(self.c.get(self.URL, {"q": "API2"}).data["count"], 1)
        self.assertEqual(self.c.get(self.URL, {"status": "FALSCH"}).status_code, 400)
        self.assertEqual(self.c.get(f"{self.URL}{self.va.pk}/").data["artikel"], self.a.pk)

    def test_aendern_uebernehmen_verwerfen(self):
        r = self.c.patch(f"{self.URL}{self.vb.pk}/", {"lieferant": self.becker.pk, "menge": "15"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["status"], r.data["menge"], r.data["lieferant"]), ("GEAENDERT", "15.000",
                                                                                    self.becker.pk))
        self.assertEqual(self.c.patch(f"{self.URL}{self.vb.pk}/", {"menge": "0"}, format="json").status_code, 400)
        self.assertEqual(self.c.put(f"{self.URL}{self.vb.pk}/", {}, format="json").status_code, 405)
        self.assertEqual(self.c.delete(f"{self.URL}{self.vb.pk}/").status_code, 405)
        self.assertEqual(self.c.post(self.URL, {}, format="json").status_code, 405)
        r = self.c.post(f"{self.URL}uebernehmen/", {"ids": [self.va.pk, self.vb.pk]}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(len(r.data["bestellungen"]), 2)
        self.assertEqual(r.data["uebersprungen"], [])
        self.assertTrue(all(b["status"] == "ENTWURF" for b in r.data["bestellungen"]))
        self.assertEqual(self.c.post(f"{self.URL}uebernehmen/", {"ids": [self.va.pk]}, format="json").status_code,
                         409)
        self.assertEqual(self.c.post(f"{self.URL}uebernehmen/", {"ids": [999999]}, format="json").status_code, 400)
        self.assertEqual(self.c.post(f"{self.URL}uebernehmen/", {"ids": []}, format="json").status_code, 400)
        r = self.c.get(self.URL, {"status": "UEBERNOMMEN"})
        self.assertEqual(r.data["count"], 2)
        self.assertIsNotNone(r.data["results"][0]["bestellung"])

    def test_verwerfen(self):
        r = self.c.post(f"{self.URL}verwerfen/", {"ids": [self.va.pk]}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.c.post(f"{self.URL}verwerfen/", {"ids": [self.va.pk], "grund": "zu teuer"}, format="json")
        self.assertEqual((r.status_code, r.data["verworfen"]), (200, 1))
        self.assertEqual(Bestellvorschlag.objects.get(pk=self.va.pk).verwerfgrund, "zu teuer")

    def test_rechte_api(self):
        c = APIClient()
        c.force_authenticate(self.lager)
        self.assertEqual(c.get(self.URL).status_code, 200)
        self.assertEqual(c.patch(f"{self.URL}{self.va.pk}/", {"menge": "5"}, format="json").status_code, 403)
        self.assertEqual(c.post(f"{self.URL}uebernehmen/", {"ids": [self.va.pk]}, format="json").status_code, 403)
        self.assertEqual(c.post(f"{self.URL}verwerfen/", {"ids": [self.va.pk], "grund": "x"},
                                format="json").status_code, 403)
        self.assertEqual(c.post("/api/v1/einkauf/prognoselaeufe/", {}, format="json").status_code, 403)
        c.force_authenticate(self.vertrieb)
        for url in (self.URL, "/api/v1/einkauf/prognosen/", "/api/v1/einkauf/prognoselaeufe/"):
            self.assertEqual(c.get(url).status_code, 403, url)
        self.assertIn(APIClient().get(self.URL).status_code, (401, 403))

    def test_prognosen_und_laeufe(self):
        r = self.c.get("/api/v1/einkauf/prognosen/", {"artikel": self.a.pk})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["count"], 1)
        self.assertEqual(len(r.data["results"][0]["historie"]), 24)
        self.assertEqual(self.c.get("/api/v1/einkauf/prognosen/", {"methode": "XX"}).status_code, 400)
        r = self.c.post("/api/v1/einkauf/prognoselaeufe/", {"artikel": [self.a.pk]}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data["quelle"], r.data["artikel_anzahl"]), ("API", 1))
        r = self.c.post("/api/v1/einkauf/prognoselaeufe/", {"hintergrund": True}, format="json")
        self.assertEqual(r.status_code, 202)
        job = Job.objects.get(pk=r.data["job"])
        self.assertEqual((job.typ, job.erstellt_von), ("einkauf.prognoselauf", self.einkauf))
        r = self.c.get("/api/v1/einkauf/prognoselaeufe/")
        self.assertEqual(r.data["results"][0]["quelle"], "API")

    def test_schema_enthaelt_endpunkte(self):
        r = self.c.get("/api/v1/schema/", HTTP_ACCEPT="application/vnd.oai.openapi+json")
        self.assertEqual(r.status_code, 200)
        text = r.content.decode()
        for pfad in ("/api/v1/einkauf/bestellvorschlaege/", "/api/v1/einkauf/bestellvorschlaege/uebernehmen/",
                     "/api/v1/einkauf/bestellvorschlaege/verwerfen/", "/api/v1/einkauf/prognosen/",
                     "/api/v1/einkauf/prognoselaeufe/"):
            self.assertIn(pfad, text)


# ---------------------------------------------------------------- Query-Budget (§4.5: ≤ 15, konstant)

class QueryBudgetTests(Basis):
    def daten(self, anzahl, start):
        """Erzeugt ``anzahl`` Artikel mit Prognose und Bestellvorschlag (abwechselnd mit/ohne Lieferant)."""
        artikel = Artikel.objects.bulk_create([
            Artikel(artikelnummer=f"T-Q{start + i:04d}", bezeichnung="Mengentest", einheit=self.vorlage.einheit,
                    steuersatz=self.vorlage.steuersatz) for i in range(anzahl)])
        lauf = Prognoselauf.objects.create(gestartet_von=self.einkauf)
        Prognose.objects.bulk_create([Prognose(artikel=a, lauf=lauf, methode="GD", mape=D(i % 70),
                                               historie=[], werte=[]) for i, a in enumerate(artikel)])
        Bestellvorschlag.objects.bulk_create([Bestellvorschlag(
            lauf=lauf, artikel=a, lieferant=self.schmidt if i % 2 else None, menge=D(10), menge_berechnet=D(10),
            einzelpreis=D(1), kritisch=not i % 3, begruendung="Test", details={})
            for i, a in enumerate(artikel)])

    def test_listen_konstant(self):
        urls = [reverse("einkauf:disposition"), reverse("einkauf:disposition") + "?status=alle&kritisch=1",
                reverse("einkauf:prognose_liste"), reverse("core:dashboard_widget", args=["bestellvorschlaege"]),
                "/api/v1/einkauf/bestellvorschlaege/", "/api/v1/einkauf/prognosen/",
                "/api/v1/einkauf/prognoselaeufe/"]
        self.client.force_login(self.einkauf)
        self.daten(5, 0)
        vorher = []
        for url in urls:
            cache.clear()
            self.client.get(url)  # Caches (Rechte, Module) aufwärmen
            with CaptureQueriesContext(connection) as q:
                self.assertEqual(self.client.get(url).status_code, 200, url)
            vorher.append(len(q))
        self.daten(120, 1000)  # mehr als eine Seite (Paginierung 50)
        for url, n in zip(urls, vorher):
            cache.clear()
            self.client.get(url)
            with CaptureQueriesContext(connection) as q:
                r = self.client.get(url)
            self.assertLessEqual(len(q), 15, url)
            self.assertEqual(len(q), n, url)
            if url.startswith("/api/") and "laeufe" not in url:
                self.assertEqual(len(r.json()["results"]), 50, url)


# ---------------------------------------------------------------- Job und Befehl

class JobBefehlTests(Basis):
    def test_jobfunktion_rechte(self):
        from apps.jobs.registry import JobFehler

        from .jobtypen import prognoselauf

        meldungen = []
        k = SimpleNamespace(benutzer=self.einkauf, parameter={"artikel": [self.vorlage.pk]},
                            fortschritt=lambda p, t="": meldungen.append(p), job=SimpleNamespace(zeitplan_id=None))
        erg = prognoselauf(k)
        self.assertEqual((erg["artikel"], erg["vorschlaege"]), (1, 1))
        self.assertEqual(meldungen[-1], 100)
        for benutzer in (self.lager, None):
            with self.assertRaises(JobFehler):
                prognoselauf(SimpleNamespace(benutzer=benutzer, parameter={}, fortschritt=lambda p, t="": None,
                                             job=SimpleNamespace(zeitplan_id=None)))
        erg = prognoselauf(SimpleNamespace(benutzer=None, parameter={}, fortschritt=lambda p, t="": None,
                                           job=SimpleNamespace(zeitplan_id=1)))
        self.assertGreater(erg["artikel"], 1)
        self.assertIsNone(Prognoselauf.objects.first().gestartet_von)

    def test_standard_zeitplan_inaktiv(self):
        from apps.jobs.models import Zeitplan
        from apps.jobs.queue import standard_zeitplaene_anlegen

        standard_zeitplaene_anlegen()
        z = Zeitplan.objects.get(typ="einkauf.prognoselauf")
        self.assertFalse(z.aktiv)
        self.assertEqual(z.intervall_minuten, 1440)

    def test_befehl(self):
        out = StringIO()
        call_command("erp_forecast", stdout=out)
        self.assertIn("Artikel", out.getvalue())
        self.assertEqual(Prognoselauf.objects.first().quelle, "BEFEHL")
        out = StringIO()
        call_command("erp_forecast", artikel=[self.vorlage.artikelnummer], stdout=out)
        self.assertEqual(Prognoselauf.objects.first().artikel_anzahl, 1)
        call_command("erp_forecast", hintergrund=True, stdout=StringIO())
        job = Job.objects.get(typ="einkauf.prognoselauf")
        self.assertIsNotNone(job.zeitplan_id)
